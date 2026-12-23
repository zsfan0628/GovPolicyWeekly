import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from gov_report.archive import catalogue
from gov_report.review import Report
from gov_report.task_state import TaskState


class ArchivedEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / "runtime"

    def report(self, name, body, *, stored=None, **fields):
        folder = self.root / name
        folder.mkdir()
        pdf = folder / "测试周报_2026-11-22_至_2026-11-28.pdf"
        pdf.write_bytes(b"test")
        row = dict(title="关于有关事项的通知", category="政策文件", summary="请各单位按要求落实。",
                   source_name="甲站", publish_date="2026-11-23", url="https://example.test/notice",
                   content_hash=hashlib.sha1(body.encode()).hexdigest())
        row.update(fields)
        (folder / "data.json").write_text(json.dumps([row], ensure_ascii=False), encoding="utf-8")

        task = TaskState(self.runtime / name / "task.sqlite3", dict(output_dir=str(folder)))
        candidate = {**row, **(stored or {})}
        url = candidate["url"]
        task.put("candidate", candidate["source_name"], url,
                 dict(status="included", item=dict(url=url), record=candidate, article=dict(url=url, text=body)))
        return dict(reportPath=str(pdf), reportDate="2026-11-29 10:00", reviewable=True,
                    revision=False, records=[row])

    def check_views(self, report, expected, *, has_body=True, **options):
        review = Report(report["reportPath"], **options)
        view = review.view()
        row, = view["rows"]
        self.assertEqual(row["hasBody"], has_body)
        self.assertEqual(row["focus"], expected)
        self.assertFalse(row["modified"])
        self.assertEqual(view["edits"], 0)
        self.assertEqual(review.original, report["records"])
        data = catalogue([report], **options)
        for section in ("recent", "documents"):
            entry, = data[section]
            self.assertEqual((entry["focus"], entry["reason"]), (row["focus"], row["focus_reason"]), section)
            self.assertEqual(entry["basis"], row.get("focus_basis", ""), section)
        return row

    def test_body_only_industry_evidence_is_read_only(self):
        report = self.report("legacy", "本通知适用于全市农药生产企业。")
        original = deepcopy(report)

        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        for options in (dict(runtime=self.runtime), dict(checkpoint=self.runtime / "legacy" / "task.sqlite3")):
            with self.subTest(options=options):
                row = self.check_views(report, "直接相关", **options)
                self.assertIn("农药", row["focus_reason"])
                self.assertEqual(row["focus_basis"], "存档正文")
                self.assertEqual(report, original)
                self.assertEqual(snapshot(), before)

    def test_wrong_source_or_hash_cannot_supply_a_body(self):
        for name, stored in (("source", dict(source_name="乙站")),
                             ("hash", dict(content_hash=hashlib.sha1(b"other").hexdigest()))):
            with self.subTest(name=name):
                report = self.report(name, "本次开展化工园区认定工作。", stored=stored)
                row = self.check_views(report, "泛政务参考", has_body=False, runtime=self.runtime)
                self.assertNotEqual(row["focus_basis"], "存档正文")

    def test_manual_focus_and_reason_take_priority_over_body(self):
        reason = "按人工确认的周报分类展示"
        report = self.report("manual", "本通知适用于农药经营企业。", decision_source="人工审核",
                             focus="泛政务参考", focus_reason=reason)
        row = self.check_views(report, "泛政务参考", runtime=self.runtime)
        self.assertEqual(row["focus_reason"], reason)

    def test_same_url_versions_use_their_own_task_even_with_a_checkpoint_hint(self):
        newer = self.report("new", "本次开展化工园区认定工作。")
        older = self.report("old", "本次开展农药登记工作。")
        options = dict(runtime=self.runtime, checkpoint=self.runtime / "old" / "task.sqlite3")
        data = catalogue([newer, older], **options)
        doc, = data["documents"]
        recent, = data["recent"]
        self.assertEqual(recent["path"], newer["reportPath"])
        self.assertIn("化工园区", recent["reason"])
        self.assertEqual((recent["focus"], recent["reason"]), (doc["focus"], doc["reason"]))
        self.assertEqual(len(doc["versions"]), 2)
        for version, report, term in zip(doc["versions"], (newer, older), ("化工园区", "农药")):
            self.assertEqual(version["path"], report["reportPath"])
            row, = Report(report["reportPath"], **options).view()["rows"]
            self.assertEqual(version["focus"], "直接相关")
            self.assertEqual(version["basis"], "存档正文")
            self.assertIn(term, version["reason"])
            self.assertEqual((row["focus"], row["focus_reason"]), (version["focus"], version["reason"]))

    def test_legacy_personnel_view_shows_the_archived_promotion_decision(self):
        decision = "李四同志晋升市财政局四级调研员。"
        report = self.report("personnel", "经研究决定：\n" + decision, title="人事任免通知", category="人事任免")
        row = self.check_views(report, "人事任免", runtime=self.runtime)
        fact, = row["personnel_facts"]
        self.assertEqual((fact["name"], fact["action"], fact["office"]), ("李四", "晋升", "市财政局四级调研员"))
        self.assertIn(decision, fact["quote"])
        self.assertIn(decision, row["suggestion"])
