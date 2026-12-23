import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gov_report import body_search
from gov_report.archive import catalogue
from gov_report.body_search import search_bodies
from gov_report.task_state import TaskState


def record(key="notice", **fields):
    return dict(title="项目通知", source_name="甲局", url=f"https://example.test/{key}",
                publish_date="2026-11-23", focus="直接相关", summary="年度计划") | fields


class BodySearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / "runtime"

    def report(self, name, *entries, revision=False):
        folder = self.root / name
        folder.mkdir(parents=True)
        pdf = folder / "测试周报_2026-11-22_至_2026-11-28.pdf"
        pdf.write_bytes(b"test")
        rows = [row for row, body in entries]
        (folder / "data.json").write_text(json.dumps(rows), encoding="utf-8")
        if revision:
            (folder / "review_log.json").write_text("{}", encoding="utf-8")
        elif any(body is not None for row, body in entries):
            task = TaskState(self.runtime / name / "task.sqlite3", dict(output_dir=str(folder)))
            for row, body in entries:
                if body is not None:
                    task.put("candidate", row["source_name"], row["url"],
                             dict(status="included", record=row, article=dict(text=body)))
        return dict(reportPath=str(pdf), reportDate="2026-11-29", reviewable=True,
                    revision=revision, records=rows)

    def test_requires_a_body_term_and_returns_its_literal_spelling_and_context(self):
        row = record(region="甲市", document_number="财〔2026〕1号",
                     related_directions="节能", official_document_type="通知书")
        body = "甲局年度计划，预算已定。\n" + "前文" * 80 + "按 AbC+1 标准执行。\n" + "后文" * 80
        docs = catalogue([self.report("a", (row, body))])["documents"]
        metadata = "  项目\t甲局 年度 财〔2026〕1号 节能 2026-11-23 甲市 通知书"
        result = search_bodies(docs, metadata + "\nabc+1  预算", runtime=self.runtime)
        hit = result["matches"][docs[0]["reviewKey"]]
        self.assertEqual(hit["word"], "AbC+1")
        self.assertIn(hit["word"], hit["snippet"])
        self.assertIn(hit["snippet"], body)
        self.assertNotIn("\n", hit["snippet"])
        self.assertLess(len(hit["snippet"]), 120)
        for query in (metadata, "甲局 年度", "预算 缺词", "example.test 预算", "AbC.1"):
            with self.subTest(query=query):
                self.assertEqual(search_bodies(docs, query, runtime=self.runtime),
                                 dict(matches={}, available=1, total=1, skipped=0))

    def test_same_url_across_reports_and_revision_stays_local_and_read_only(self):
        old = record(title="旧标题", content_hash="old")
        older = self.report("old", (old, "原有额度"))
        newer = self.report("new", (record(title="新标题", content_hash="new"), "新增额度"))
        revision = self.report("old/review-1", (dict(old, summary="修订摘要"), None), revision=True)
        docs = catalogue([newer, revision, older])["documents"]
        new, revised, original = docs[0]["versions"]
        options = dict(runtime=self.runtime, checkpoint=self.runtime / "old" / "task.sqlite3")

        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        result = search_bodies(docs, "原有", **options)
        self.assertEqual((result["available"], result["total"], result["skipped"]), (3, 3, 0))
        self.assertEqual(set(result["matches"]), {original["reviewKey"], revised["reviewKey"]})
        self.assertEqual(list(search_bodies(docs, "修订 原有", **options)["matches"]), [revised["reviewKey"]])
        self.assertEqual(list(search_bodies(docs, "新增", **options)["matches"]), [new["reviewKey"]])
        self.assertFalse(search_bodies(docs, "新标题 原有", **options)["matches"])
        self.assertEqual(snapshot(), before)

    def test_duplicate_url_in_one_report_never_borrows_another_source_or_hash(self):
        other = record(source_name="乙局", content_hash="second")
        report = self.report("a", (record(), "甲正文"), (other, "乙正文"),
                             (dict(other, content_hash="absent"), None))
        docs = catalogue([report])["documents"]
        first, second, stale = docs[0]["versions"]
        for version, query in ((first, "甲正文"), (second, "乙正文")):
            result = search_bodies(docs, query, runtime=self.runtime)
            self.assertEqual(list(result["matches"]), [version["reviewKey"]])
            self.assertEqual((result["available"], result["total"]), (2, 3))

    def test_reordered_records_are_resolved_by_edition_and_replacements_are_ignored(self):
        a, b = record("a"), record("b")
        report = self.report("run", (a, "第一份"), (b, "第二份"))
        docs = catalogue([report])["documents"]
        data = self.root / "run" / "data.json"
        data.write_text(json.dumps([b, a]), encoding="utf-8")
        result = search_bodies(docs, "第一份", runtime=self.runtime)
        self.assertEqual(list(result["matches"]), [docs[0]["reviewKey"]])
        self.assertEqual(result["available"], 2)
        data.write_text(json.dumps([dict(a, summary="替换"), b]), encoding="utf-8")
        self.assertEqual(search_bodies(docs, "第一份", runtime=self.runtime),
                         dict(matches={}, available=1, total=2, skipped=0))

    def test_missing_or_corrupt_lists_count_once_each_but_missing_bodies_do_not(self):
        bad = self.report("bad", (record("a"), None), (record("b"), None))
        missing = self.report("missing", (record("c"), None))
        empty = self.report("empty", (record("d"), None))
        good = self.report("good", (record("e"), "仍可查找"))
        docs = catalogue([bad, missing, empty, good])["documents"]
        (self.root / "bad" / "data.json").write_text("{", encoding="utf-8")
        (self.root / "missing" / "data.json").unlink()
        result = search_bodies(docs, "查找", runtime=self.runtime)
        self.assertEqual((result["available"], result["total"], result["skipped"]), (1, 5, 2))
        self.assertEqual(len(result["matches"]), 1)

    @patch.object(body_search, "_BATCH_SIZE", 2)
    def test_batches_read_each_list_once_and_honor_cancellation(self):
        report = self.report("run", *((record(str(i)), "正文") for i in range(5)))
        docs = catalogue([report])["documents"]
        with patch.object(body_search, "checkpoint_index", wraps=body_search.checkpoint_index) as index, \
             patch.object(body_search, "read_records", wraps=body_search.read_records) as read, \
             patch.object(body_search, "saved_bodies", wraps=body_search.saved_bodies) as load:
            search_bodies(docs, " \t ", runtime=self.runtime)
            search_bodies(docs, "正文", runtime=self.runtime, cancelled=lambda: True)
            index.assert_not_called()
            read.assert_not_called()
            result = search_bodies(docs, "正文", runtime=self.runtime)
            self.assertEqual(len(result["matches"]), 5)
            index.assert_called_once()
            read.assert_called_once()
            self.assertEqual([len(call.args[1]) for call in load.call_args_list], [2, 2, 1])
            load.reset_mock()
            search_bodies(docs, "正文", runtime=self.runtime, cancelled=lambda: load.called)
            load.assert_called_once()
