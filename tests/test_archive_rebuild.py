import json
import tempfile
import unittest
from pathlib import Path

from gov_report.review import Report
from gov_report.task_state import TaskState


class ArchiveRebuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.folder = root / "legacy"
        self.folder.mkdir()
        self.pdf = self.folder / "测试周报_2026-11-22_至_2026-11-28.pdf"
        self.pdf.write_bytes(b"original")
        self.data = self.folder / "data.json"
        self.runtime = root / "runtime"
        self.task = TaskState(self.runtime / "legacy" / "task.sqlite3", dict(output_dir=str(self.folder)))
        self.rows = []

    def add(self, body=None, **fields):
        url = f"https://example.test/notice/{len(self.rows)}"
        row = dict(title="关于有关事项的通知", category="政策文件", source_name="测试部门",
                   url=url, publish_date="2026-11-23", summary="请各单位落实。", policy_tier="泛政务参考")
        row.update(fields)
        self.rows.append(row)
        if body is not None:
            self.task.put("candidate", row["source_name"], url,
                          dict(status="included", item=dict(url=url), record=row, article=dict(url=url, text=body)))

    def report(self):
        self.data.write_text(json.dumps(self.rows, ensure_ascii=False), encoding="utf-8")
        return Report(self.pdf, runtime=self.runtime)

    def test_rebuild_prepares_changes_and_exports_a_separate_revision(self):
        decision = "任命张三同志为市财政局副局长。"
        self.add("发文字号：财农〔2026〕84号\n本通知适用于农药生产企业。")
        self.add("本次开展排污许可专项检查。", policy_tier="强行业相关")
        self.add("经研究决定：\n" + decision, category="人事任免", title="人事任免通知", summary="更多功能请先登录。")
        report = self.report()
        originals = {p: p.read_bytes() for p in (self.pdf, self.data, self.task.path)}

        draft = report.rebuilt()
        self.assertIsInstance(draft, Report)
        self.assertIsNot(draft, report)
        self.assertEqual(report.records, self.rows)
        self.assertEqual(report.changes(), [])
        self.assertEqual([c["before"] for c in draft.changes()], self.rows)
        self.assertEqual(set(self.folder.iterdir()), {self.pdf, self.data})
        direct, indirect, personnel = draft.records
        self.assertEqual(direct["document_number"], "财农〔2026〕84号")
        self.assertEqual((direct["focus"], direct["policy_tier"]), ("直接相关", "强行业相关"))
        self.assertEqual((indirect["focus"], indirect["policy_tier"]), ("间接相关", "泛政务参考"))
        self.assertEqual((personnel["focus"], personnel["policy_tier"]), ("人事任免", "人事任免"))
        fact, = personnel["personnel_facts"]
        self.assertEqual((fact["quote"], personnel["summary"]), (decision, decision))

        result = draft.export()
        self.assertEqual(result.parent.parent, self.folder)
        self.assertTrue(result.read_bytes().startswith(b"%PDF-"))
        saved = Report(result, runtime=self.runtime)
        self.assertTrue(saved.revision)
        self.assertEqual(saved.records, draft.records)
        self.assertEqual(saved.changes(), [])
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content, path.name)

    def test_skips_manual_existing_focus_and_missing_body_even_in_mixed_report(self):
        body = "本通知适用于农药经营企业。"
        self.add(body)
        self.add(body, decision_source="人工审核", summary="已人工核对。")
        self.add(body, decision_source="人工补录", summary="手工补录摘要。")
        self.add(body, focus="泛政务参考", focus_reason="已有分类依据")
        self.add(summary="摘要涉及农药登记。")
        draft = self.report().rebuilt()
        self.assertEqual([c["before"] for c in draft.changes()], self.rows[:1])
        self.assertEqual(draft.records[1:], self.rows[1:])

    def test_keeps_valid_summary_or_login_prompt_without_a_decision(self):
        self.add("李四同志任市局副局长。", category="人事任免", summary="李四出任市局副局长。")
        self.add("经研究决定，现予通知。", category="人事任免", summary="请先登录。")
        draft = self.report().rebuilt()
        self.assertEqual([r["summary"] for r in draft.records], [r["summary"] for r in self.rows])
        self.assertTrue(draft.records[0]["personnel_facts"])
        self.assertFalse(draft.records[1].get("personnel_facts"))

    def test_rejects_pending_edits_without_losing_them(self):
        self.add("开展化工园区认定工作。")
        self.add()
        report = self.report()
        report.change(1, "修订标题", "2026-11-23", "泛政务参考", "待保存摘要", "测试部门", self.rows[1]["url"])
        with self.assertRaises(ValueError):
            report.rebuilt()
        self.assertEqual(report.records[0], self.rows[0])
        self.assertEqual(report.records[1]["summary"], "待保存摘要")

    def test_rejects_report_without_eligible_rows(self):
        self.add("开展化工园区认定工作。", focus="直接相关")
        self.add("开展排污许可检查。", decision_source="人工审核")
        self.add()
        report = self.report()
        with self.assertRaises(ValueError):
            report.rebuilt()
        self.assertEqual(report.records, self.rows)
