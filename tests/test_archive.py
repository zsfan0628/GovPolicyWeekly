import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gov_report.archive import Archive, catalogue, compare_reports, edition_key, text_comparison
from gov_report.review import Report
from gov_report.task_state import TaskState


WEEK = "2026-11-22_至_2026-11-28"
PREVIOUS = "2026-11-15_至_2026-11-21"


def record(slug, **fields):
    row = dict(title="测试通知" + slug, url=f"https://example.test/{slug}.html",
               source_name="甲站", publish_date="2026-11-23", summary="测试摘要")
    return {**row, **fields}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class ArchiveCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def report(self, name, records, period=WEEK, *, revision=False, sources=None):
        folder = self.root / name
        folder.mkdir()
        pdf = folder / f"测试周报_{period}.pdf"
        pdf.write_bytes(b"test")
        write_json(folder / "data.json", records)
        if sources is not None:
            write_json(folder / "coverage_summary.json", dict(total=len(sources), sources=sources))
        if revision:
            write_json(folder / "review_log.json", {})
        return dict(reportPath=str(pdf), reportDate="2026-11-29 10:00", reviewable=True,
                    revision=revision, records=records)


class CatalogueTests(ArchiveCase):
    def test_latest_uses_period_and_pairs_only_adjacent_original_tasks(self):
        earlier = self.report("rerun", [record("old")], PREVIOUS)
        revision = self.report("revision", [record("edited")], revision=True)
        newest = self.report("newest", [record("new")], sources=[
            dict(name="甲站", issues=[dict(status="detail_failed", failure_kind="content_unparsed")]),
            dict(name="乙站", details=[dict(status="failed", column="文件库")])])
        middle = self.report("middle", [])
        first = self.report("first", [])
        previous = self.report("previous", [], PREVIOUS)
        skipped = self.report("invalid", [record("skip")])
        skipped["reviewable"] = False
        # Newest file first: an older week was regenerated after the latest week.
        data = catalogue([skipped, earlier, newest, revision, middle, first, previous])
        self.assertEqual(data["latest"]["path"], newest["reportPath"])
        self.assertEqual([r["title"] for r in data["recent"]], ["测试通知new"])
        self.assertEqual({d["title"] for d in data["documents"]}, {"测试通知new", "测试通知edited", "测试通知old"})
        self.assertEqual([(p["before"]["path"], p["after"]["path"]) for p in data["pairs"]],
                         [(a["reportPath"], b["reportPath"]) for a, b in
                          [(middle, newest), (first, middle), (previous, earlier)]])
        self.assertEqual(data["sites"], 2)
        self.assertEqual([(i["group"], i["uid"]) for i in data["issues"]], [("body", -2), ("column", -3)])

    def test_missing_coverage_is_not_a_clean_run_and_runtime_can_supply_evidence(self):
        report = self.report("latest", [record("file")])
        missing = catalogue([report])
        self.assertTrue(missing["unavailable"])
        self.assertEqual(len(missing["documents"]), 1)
        issue = dict(url="https://example.test/missing", status="unjudged", title="待核候选")
        coverage = dict(total=1, sources=[dict(name="甲站", issues=[issue])])
        write_json(self.root / "latest" / "runtime_summary.json", dict(coverage=coverage))
        restored = catalogue([report])
        self.assertFalse(restored["unavailable"])
        self.assertEqual(restored["sites"], 1)
        self.assertEqual(restored["issues"][0]["group"], "unjudged")
        self.assertEqual(restored["issues"][0]["key"], catalogue([report])["issues"][0]["key"])

    def test_url_versions_preserve_per_report_locations_and_search_terms(self):
        current = record("notice", url="https://example.test/notice?id=1", title="设备更新管理办法", region="甲市")
        old = dict(current, url="http://www.example.test/notice?id=1&utm_source=test#top",
                   title="历史版本标题", summary="旧摘要ABC", publish_date="2026-11-18", region="乙市", source_name="乙站")
        other = dict(current, url="https://example.test/notice?id=2", title="其他文件")
        newer = self.report("new", [other, current])
        older = self.report("old", [old], PREVIOUS)
        data = catalogue([newer, older])
        self.assertEqual(len(data["documents"]), 2)
        doc = next(d for d in data["documents"] if d["url"] == current["url"])
        self.assertEqual(doc["key"], data["recent"][1]["key"])
        self.assertEqual([(v["path"], v["uid"], v["title"]) for v in doc["versions"]],
                         [(newer["reportPath"], 1, current["title"]), (older["reportPath"], 0, old["title"])])
        self.assertEqual([(v["date"], v["summary"], v["region"], v["agency"]) for v in doc["versions"]],
                         [("2026-11-23", "测试摘要", "甲市", "甲站"), ("2026-11-18", "旧摘要ABC", "乙市", "乙站")])
        self.assertCountEqual(data["regions"], ["甲市", "乙市"])
        self.assertCountEqual(data["agencies"], ["甲站", "乙站"])
        for term in ("历史版本标题", "旧摘要abc", "设备更新管理办法"):
            self.assertIn(term, doc["terms"])
        self.assertEqual(catalogue([older])["documents"][0]["key"], doc["key"])

    def test_related_links_require_an_unambiguous_exact_document_name(self):
        policy = record("policy", title="甲市设备更新管理办法")
        explanation = record("qa", title="一图读懂《甲市设备更新 管理办法》", source_name="乙站")
        other = record("other", title="乙市设备更新管理办法")
        ambiguous = record("both", title="《甲市设备更新管理办法》和《乙市设备更新管理办法》解读")
        a = self.report("a", [other, policy, ambiguous])
        b = self.report("b", [explanation], PREVIOUS)
        docs = {d["title"]: d for d in catalogue([a, b])["documents"]}
        for left, right in [(policy, explanation), (explanation, policy)]:
            target = docs[right["title"]]
            self.assertEqual(docs[left["title"]]["related"],
                             [{k: target[k] for k in ("key", "title", "path", "uid", "agency")}])
        for row in (other, ambiguous):
            self.assertFalse(docs[row["title"]]["related"])

    def test_short_second_quoted_name_still_makes_topic_ambiguous(self):
        policy = record("policy", title="甲市设备更新管理办法")
        mixed = record("mixed", title="解读《甲市设备更新管理办法》和《乙细则》")
        docs = catalogue([self.report("both", [policy, mixed])])["documents"]
        self.assertEqual(len(docs), 2)
        for doc in docs:
            self.assertFalse(doc["related"])


class CompareReportsTests(ArchiveCase):
    def test_changed_evidence_cannot_inherit_pre_recovery_approval(self):
        a = record("shared")
        before = self.report("before", [a])["reportPath"]
        after = self.report("after", [])["reportPath"]
        old, = compare_reports(before,after)["rows"]
        self.assertEqual(old["group"], "verify")
        write_json(self.root/"after"/"data.json", [a])
        current, = compare_reports(before,after)["rows"]
        self.assertEqual(current["group"],"common")
        self.assertNotEqual(old["key"],current["key"])
        write_json(self.root/"after"/"data.json", [dict(a,summary="修订后的摘要")])
        revised, = compare_reports(before,after)["rows"]
        self.assertNotEqual(current["key"],revised["key"])

    def test_path_and_string_inputs_produce_the_same_nonempty_comparison(self):
        before = self.report("before", [record("notice")])["reportPath"]
        after = self.report("after", [record("notice", summary="补充摘要")])["reportPath"]
        expected = compare_reports(before, after)
        self.assertEqual(len(expected["rows"]), 1)
        self.assertEqual(compare_reports(Path(before), Path(after)), expected)

    def test_same_period_pairs_urls_not_row_numbers_and_explains_additions(self):
        common = record("common", summary="旧摘要")
        added = record("added")
        sources = [dict(name="甲站"), dict(name="乙站")]
        before = self.report("before", [common], sources=sources)["reportPath"]
        write_json(self.root / "before" / "rejected_candidates.json",
                   [dict(source_name="甲站", url=added["url"], status="out_of_range", reason="先前日期在期外")])
        changed = dict(common, summary="新摘要", publish_date="2026-11-24",
                       url="http://www.example.test/common.html#top")
        after = self.report("after", [added, changed], sources=sources[::-1])["reportPath"]
        diff = compare_reports(before, after)
        self.assertTrue(diff["sameScope"])
        self.assertEqual(len(diff["rows"]), 2)
        rows = {r["group"]: r for r in diff["rows"]}
        both = rows["common"]
        self.assertEqual((both["oldId"], both["newId"], both["label"]), (0, 1, "摘要有变化"))
        self.assertEqual((both["oldSummary"], both["newSummary"]), ("旧摘要", "新摘要"))
        self.assertEqual((both["oldDate"], both["newDate"]), ("2026-11-23", "2026-11-24"))
        self.assertEqual((rows["added"]["oldId"], rows["added"]["newId"]), (-1, 0))
        self.assertIn("先前日期在期外", rows["added"]["reason"])

    def test_missing_items_distinguish_exclusions_from_incomplete_evidence(self):
        body, rule, pending, blocked, absent = map(record, ("body", "rule", "pending", "blocked", "absent"))
        absent["source_name"] = "乙站"
        before = self.report("before", [body, rule, pending, blocked, absent],
                             sources=[dict(name="甲站"), dict(name="乙站")])["reportPath"]
        source = dict(name="甲站", status="failed", failed_pages=2,
                      issues=[dict(url=body["url"], status="detail_failed", failure_kind="content_unparsed")],
                      details=[dict(url=blocked["url"], status="failed")])
        after = self.report("after", [], sources=[source])["reportPath"]
        write_json(self.root / "after" / "rejected_candidates.json", [
            dict(source_name="甲站", url=body["url"], status="excluded", reason="低优先级记录"),
            dict(source_name="甲站", url=rule["url"], status="excluded", reason="非政策文件"),
            dict(source_name="甲站", url=pending["url"], status="excluded", reason="未完成复判")])
        diff = compare_reports(before, after)
        self.assertFalse(diff["sameScope"])
        self.assertEqual({r["url"]: (r["group"], r["label"], r["issueId"]) for r in diff["rows"]}, {
            body["url"]: ("verify", "正文缺失", -2), rule["url"]: ("excluded", "规则排除", -1),
            pending["url"]: ("verify", "未完成复判", -1), blocked["url"]: ("verify", "站点受阻", -1),
            absent["url"]: ("verify", "范围待核", -1)})

    def test_failed_source_stays_unverified_despite_another_source_excluding_the_url(self):
        notice = record("shared", source_name="甲站")
        before = self.report("before", [notice], sources=[dict(name="甲站"), dict(name="乙站")])
        after = self.report("after", [], sources=[dict(name="甲站", status="failed", failed_pages=1),
                                                  dict(name="乙站", status="complete")])
        write_json(self.root / "after" / "rejected_candidates.json", [
            dict(source_name="乙站", url=notice["url"], status="excluded", reason="乙站规则排除")])
        diff = compare_reports(before["reportPath"], after["reportPath"])
        self.assertEqual(len(diff["rows"]), 1)
        row = diff["rows"][0]
        self.assertEqual((row["source"], row["url"], row["group"]), ("甲站", notice["url"], "verify"))

    def test_review_keys_are_stable_per_pair_and_missing_scope_is_unknown(self):
        reports = [self.report(name, [record("same")]) for name in ("new", "middle", "old")]
        new, middle, old = [r["reportPath"] for r in reports]
        diff = compare_reports(middle, new)
        self.assertFalse(diff["sameScope"])
        key = diff["rows"][0]["key"]
        self.assertEqual(key, compare_reports(middle, new)["rows"][0]["key"])
        self.assertNotEqual(key, compare_reports(old, middle)["rows"][0]["key"])
        self.assertNotEqual(key, catalogue(reports)["documents"][0]["key"])

    def test_rejects_same_task_different_period_and_ambiguous_urls(self):
        row = record("a")
        before = self.report("before", [row])["reportPath"]
        previous = self.report("previous", [row], PREVIOUS)["reportPath"]
        duplicate = self.report("duplicate", [row, dict(row, url="http://www.example.test/a.html#top")])["reportPath"]
        invalid = self.report("invalid", [dict(row, url="file:///invalid")])["reportPath"]
        for path in (before, previous, duplicate, invalid):
            with self.subTest(path=path), self.assertRaises(ValueError):
                compare_reports(before, path)


class TextComparisonTests(ArchiveCase):
    def setUp(self):
        super().setUp()
        self.runtime = self.root / "runtime"
        self.old = record("notice", title="原稿", summary="原摘要。", content_hash="v1")
        self.new = dict(self.old, title="新稿", summary="新摘要。", content_hash="v2")
        self.left = (self.report("left", [record("other"), self.old])["reportPath"], 1)
        self.right = (self.report("right", [self.new])["reportPath"], 0)

    def checkpoint(self, side, row, body, *, item_url=None):
        folder = Path(side[0]).parent
        task = TaskState(self.runtime / folder.name / "task.sqlite3", dict(output_dir=str(folder)))
        original = item_url or row["url"]
        task.put("candidate", row["source_name"], original,
                 dict(status="included", item=dict(url=original), record=row, article=dict(url=row["url"], text=body)))

    def test_redirect_requires_both_final_url_and_content_hash(self):
        body = "重定向后的正文。"
        stale = "先前版本的正文。"
        target = record("final", content_hash=hashlib.sha1(body.encode()).hexdigest())
        pdf = self.report("redirect", [target])["reportPath"]
        side = (pdf, 0)
        # The candidate key is the list link; only the saved article and record know the final URL.
        other = dict(target, url="https://example.test/unrelated.html")
        self.checkpoint(side, other, body, item_url="https://example.test/go/other")
        self.assertNotIn(target["url"], Report(pdf, runtime=self.runtime).bodies)
        outdated = dict(target, content_hash=hashlib.sha1(stale.encode()).hexdigest())
        self.checkpoint(side, outdated, stale, item_url="https://example.test/go/old")
        self.assertNotIn(target["url"], Report(pdf, runtime=self.runtime).bodies)
        self.checkpoint(side, target, body, item_url="https://example.test/go/current")
        self.assertEqual(Report(pdf, runtime=self.runtime).bodies.get(target["url"]), body)

    def test_revision_recovers_body_from_original_task_not_another_run(self):
        original = Path(self.left[0])
        revised = dict(self.old, title="核对后的标题", summary="人工修订摘要。", decision_source="人工审核")
        revision = self.report("left/review-20261129-103000-abcdef", [revised], revision=True)
        pdf = Path(revision["reportPath"])
        write_json(pdf.parent / "review_log.json",
                   dict(original=original.name, changes=[dict(before=self.old, after=revised)]))
        # Even an identical record in another task is not the revision's own checkpoint.
        unrelated = self.report("unrelated", [self.old])
        self.checkpoint((unrelated["reportPath"], 0), self.old, "原任务正文。")
        self.assertNotIn(revised["url"], Report(pdf, runtime=self.runtime).bodies)
        self.checkpoint(self.right, self.new, "另一任务正文。")
        self.checkpoint(self.left, self.old, "原任务正文。")
        self.assertEqual(Report(original, runtime=self.runtime).bodies.get(self.old["url"]), "原任务正文。")
        result = text_comparison((str(pdf), 0), self.right, self.runtime)
        self.assertTrue(result["full"], "修订版未能复用所属任务的原始正文")
        self.assertEqual(result["items"][0]["summary"], revised["summary"])
        self.assertEqual(result["rows"], [dict(same=False, left="原任务正文。", right="另一任务正文。")])

    def test_full_text_uses_each_tasks_own_body_and_aligns_sentences(self):
        self.checkpoint(self.left, self.old, "共同条款。旧条款；\n末条！")
        self.checkpoint(self.right, self.new, "共同条款。新条款；新增条款。\n末条！")
        result = text_comparison(self.left, self.right, self.runtime)
        self.assertTrue(result["full"])
        self.assertEqual([item["title"] for item in result["items"]], ["原稿", "新稿"])
        self.assertEqual([(r["same"], r["left"], r["right"]) for r in result["rows"]], [
            (True, "共同条款。", "共同条款。"), (False, "旧条款；", "新条款；"),
            (False, "", "新增条款。"), (True, "末条！", "末条！")])

    def test_one_missing_or_stale_body_falls_back_to_both_summaries(self):
        self.checkpoint(self.left, self.old, "原正文。")
        for stale in (False, True):
            with self.subTest(stale=stale):
                if stale:
                    self.checkpoint(self.right, self.old, "不匹配的正文。")
                result = text_comparison(self.left, self.right, self.runtime)
                self.assertFalse(result["full"])
                self.assertEqual(result["rows"], [dict(same=False, left="原摘要。", right="新摘要。")])

    def test_invalid_row_and_missing_summary_cannot_produce_a_diff(self):
        empty = self.report("empty", [record("empty", summary="")])["reportPath"]
        for right in ((self.right[0], -1), (self.right[0], 1), (empty, 0)):
            with self.subTest(right=right), self.assertRaises(ValueError):
                text_comparison(self.left, right, self.runtime)

    def test_selected_edition_survives_reordering_but_not_replacement(self):
        editions = (edition_key(self.old), edition_key(self.new))
        write_json(self.root/"right"/"data.json", [record("inserted"), self.new])
        result = text_comparison(self.left,self.right,self.runtime,editions)
        self.assertEqual(result["items"][1]["title"],self.new["title"])
        write_json(self.root/"right"/"data.json", [dict(self.new,summary="新内容。")])
        with self.assertRaisesRegex(ValueError,"版本已变化"):
            text_comparison(self.left,self.right,self.runtime,editions)

    def test_whitespace_only_summary_is_not_comparable_text(self):
        blank = self.report("blank", [record("blank", summary=" \t\n　")])["reportPath"]
        other = self.report("other", [record("other", summary="  ")])["reportPath"]
        for left in (self.left, (other, 0)):
            with self.subTest(left=left), self.assertRaises(ValueError):
                text_comparison(left, (blank, 0), self.runtime)


class ArchiveStateTests(ArchiveCase):
    def open_archive(self):
        archive = Archive(None)
        archive.configure(self.root / "preferences")
        return archive

    def test_review_undo_restores_previous_or_unset_without_losing_other_marks(self):
        archive = self.open_archive()
        archive.mark("doc", "star", "yes")
        archive.mark("doc", "read", "yes")
        archive.mark("doc", "note", "需确认适用日期")
        archive.mark("doc", "review", "later")
        # The review and comparison panes undo by writing back the prior decision.
        previous = archive.decisions["doc"]
        archive.mark("doc", "review", "done")
        archive.mark("pair", "review", "done")
        self.assertEqual(self.open_archive().decisions, {"doc": "done", "pair": "done"})
        archive.mark("doc", "review", previous)
        archive.mark("pair", "review", "")
        restored = self.open_archive()
        self.assertEqual(restored.decisions, {"doc": "later"})
        self.assertEqual(restored.favorites, {"doc": True})
        self.assertEqual(restored.marks, {"doc": dict(star="yes", read="yes", note="需确认适用日期", review="later")})

    def test_positions_are_per_report_and_topics_toggle_across_restarts(self):
        newest = self.report("new", [record("same")])
        previous = self.report("old", [record("same")], PREVIOUS)
        snapshot = catalogue([newest, previous])
        key = snapshot["documents"][0]["key"]
        archive = self.open_archive()
        topic = dict(label="设备更新", query="设备", region="甲市")
        archive.toggleTopic(topic)
        archive.remember(newest["reportPath"], dict(key=key, offset=42))
        archive.remember(previous["reportPath"], dict(key=key, offset=7))
        restored = self.open_archive()
        restored.replace(snapshot)
        self.assertEqual(restored.document(key)["title"], "测试通知same")
        self.assertEqual(restored.lastReading, key)
        self.assertEqual(restored.position(newest["reportPath"]), dict(key=key, offset=42))
        self.assertEqual(restored.position(previous["reportPath"]), dict(key=key, offset=7))
        self.assertEqual(restored.topics, [topic])
        restored.toggleTopic(dict(topic))
        self.assertEqual(self.open_archive().topics, [])
        self.assertEqual(json.loads((self.root / "new" / "data.json").read_text(encoding="utf-8")), newest["records"])

    def test_invalid_saved_entries_do_not_hide_valid_marks_or_topics(self):
        archive = self.open_archive()
        archive.path.parent.mkdir()
        write_json(archive.path, dict(marks={"good": {"star": "yes"}, "bad": None},
                                      topics=[None, {}, {"label": "设备"}], positions=["invalid"]))
        restored = self.open_archive()
        self.assertEqual(restored.favorites, {"good": True})
        self.assertEqual(restored.topics, [{"label": "设备"}])
        self.assertEqual(restored.position("missing"), {})
        archive.path.write_text("{", encoding="utf-8")
        recovered = self.open_archive()
        self.assertFalse(recovered.marks)
        recovered.mark("doc", "read", "yes")
        self.assertEqual(self.open_archive().marks, {"doc": {"read": "yes"}})

    def test_late_results_cannot_overwrite_newer_selections(self):
        reports = [self.report(name, [record(name)]) for name in ("new", "middle", "old")]
        new, middle, old = [r["reportPath"] for r in reports]
        archive = self.open_archive()
        # Capture workers so their completion order is deterministic without a Qt event loop.
        with patch("gov_report.archive.threading") as threads:
            archive.replace(catalogue(reports))
            archive.compare(1)
            archive.compareTexts(old, 0, middle, 0)
            archive.compareTexts(middle, 0, new, 0)
            self.assertTrue(archive.diff["loading"])
            self.assertTrue(archive.textResult["loading"])
            for call in reversed(threads.Thread.call_args_list):
                call.kwargs["target"]()
        self.assertFalse(archive.diff["loading"])
        self.assertFalse(archive.diff["error"])
        self.assertEqual((archive.diff["index"], archive.diff["before"], archive.diff["after"]), (1, old, middle))
        self.assertEqual([item["title"] for item in archive.textResult["items"]], ["测试通知middle", "测试通知new"])
