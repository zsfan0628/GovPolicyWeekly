import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import ui_preview
from gov_report.archive import catalogue, site_history
from gov_report.review import Report


HOME = "https://a.test/"
OLD = HOME + "old/"
NEW = HOME + "policy/?type=1"
WEEK = ("2026-11-22", "2026-11-28")


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class SiteInspectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        config = self.root / "config"
        config.mkdir()
        # Supply both companion files so Sources never falls back to the installed catalogue.
        write_json(config / "map-regions.yaml", [])
        write_json(config / "crawl_scope.yaml", {"column_names": ["政策文件"]})
        write_json(config / "sources.yaml", [
            dict(name="甲站", region="甲地", base_url=HOME, list_urls=[OLD, HOME + "news/", NEW],
                 channel_names={OLD: "政策文件", HOME + "news/": "动态"}, entry_overrides={OLD: NEW}),
            dict(name="乙站", region="甲地", base_url="http://b.test/", list_urls=["http://b.test/list"]),
            dict(name="丙站", region="乙地", base_url="file:///not-a-site", list_urls=["https://user@c.test/"]),
        ])
        with patch.multiple(ui_preview, ROOT=self.root, APP_DIR=self.root):
            self.workspace = ui_preview.Workspace(ui_preview.Sources())
        self.workspace.archive.configure(self.root)

    def files(self):
        return {p.relative_to(self.root): (p.stat().st_mtime_ns, p.read_bytes())
                for p in self.root.rglob("*") if p.is_file()}

    def report(self, folder, sources, *, revision=False):
        directory = self.root / folder
        directory.mkdir()
        pdf = directory / f"测试周报_{WEEK[0]}_至_{WEEK[1]}.pdf"
        pdf.write_bytes(b"test")
        write_json(directory / "data.json", [])
        write_json(directory / "coverage_summary.json", dict(total=len(sources), sources=sources))
        return dict(reportPath=str(pdf), reportDate="2026-11-29 09:00", reviewable=True,
                    records=[], revision=revision, fingerprint=folder)

    def test_uncollected_site_shows_only_effective_entries_without_selecting_it(self):
        w = self.workspace
        w.sources.selectAll(False)
        before = deepcopy((w.sources.source_data, w.sources.rows, w.archive.state))
        files = self.files()
        self.assertEqual(w.inspectSite("不存在"), {})
        self.assertEqual(w.siteProgress["sites"], {})
        self.assertEqual(w.siteProgress["regions"], {})
        info = w.inspectSite("甲站")
        self.assertEqual((info["name"], info["url"]), ("甲站", HOME))
        self.assertEqual(info["channels"], [dict(title="政策文件", url=NEW)])
        self.assertEqual((info["start"], info["end"], info["path"]), ("", "", ""))
        self.assertEqual((info["status"], info["issues"], info["pages"], info["failed"]), ({}, [], 0, 0))
        self.assertEqual(w.inspectSite("乙站")["channels"], [
            dict(title="站点首页", url="http://b.test/"), dict(title="栏目入口", url="http://b.test/list")])
        unsafe = w.inspectSite("丙站")
        self.assertFalse(unsafe["url"])
        self.assertFalse(any(c["url"] for c in unsafe["channels"]))
        self.assertEqual((w.sources.source_data, w.sources.rows, w.archive.state), before)
        self.assertEqual(self.files(), files)

    def test_archived_issues_keep_global_review_ids_after_site_and_boundary_filtering(self):
        report = self.report("archive", [
            dict(name="乙站", issues=[dict(title="其他站点", status="unjudged")],
                 boundary_date_checks=[dict(title="其他站点日期")]),
            dict(name="甲站", status="partial", pages=9, failed_pages=1, counts={"included": 3},
                 issues=[dict(title="正文", failure_kind="content_unparsed", url=HOME + "1"),
                         dict(title="失效", failure_kind="not_found", url="javascript:void(0)")],
                 details=[dict(column="已完成", status="complete"),
                          dict(column="公告", status="failed", url=NEW, http_status=503)],
                 boundary_date_checks=[dict(title="日期边界")]),
        ])
        w = self.workspace
        files = self.files()
        w.archive.replace(catalogue([report]))
        before = deepcopy((w.archive.content, w.archive.state))
        info = w.inspectSite("甲站")
        self.assertEqual(info["path"], report["reportPath"])
        self.assertEqual((info["start"], info["end"]), WEEK)
        self.assertEqual((info["pages"], info["failed"]), (9, 1))
        self.assertEqual(info["status"], dict(status="partial", label="待核查", hits=3))
        self.assertEqual([(i["group"], i["uid"], i["url"]) for i in info["issues"]],
                         [("body", -4, HOME + "1"), ("missing", -5, ""), ("column", -6, NEW)])
        self.assertEqual(info["issues"][-1]["http_status"], 503)
        review = {r["uid"]: r for r in Report(info["path"]).view()["rows"]}
        for issue in info["issues"]:
            row = review[issue["uid"]]
            self.assertEqual((row["source_name"], row["title"], row["key"]),
                             ("甲站", issue["title"], issue["key"]))
        self.assertEqual((w.archive.content, w.archive.state), before)
        self.assertEqual(self.files(), files)

    def test_running_then_recent_task_supersedes_archive_until_coverage_is_cleared(self):
        w = self.workspace
        report = self.report("last", [
            dict(name="甲站", status="complete", pages=18, counts={"included": 8}),
            dict(name="丙站", status="failed", failed_pages=5, details=[dict(status="failed")]),
        ])
        w.archive.replace(catalogue([report]))
        archived = w.siteProgress
        self.assertTrue(archived["archived"])
        self.assertEqual(archived["regions"]["乙地"], dict(total=1, done=1, active=0, issues=1))
        self.assertEqual(w.inspectSite("甲站")["status"]["hits"], 8)
        w._running = True
        w._active = [r for r in w.sources.rows if r["region"] == "甲地"]
        w._active_sources = {"甲站": "列表"}
        w._site_hits = {"甲站": 2}
        live = w.siteProgress
        self.assertFalse(live["archived"])
        self.assertEqual(live["sites"]["甲站"], dict(status="running", label="采集中", hits=2))
        self.assertEqual(live["sites"]["乙站"], dict(status="pending", label="等待中", hits=0))
        self.assertEqual(live["regions"], {"甲地": dict(total=2, done=0, active=1, issues=0)})
        self.assertEqual(w.inspectSite("甲站")["pages"], 0)
        w._coverage = dict(start_date="2026-11-29", end_date="2026-12-05", pending=1, sources=[
            dict(name="甲站", status="partial", pages=6, failed_pages=2, counts={"included": 4},
                 issues=[dict(title="复判", status="llm_failed", url="file:///local")],
                 boundary_date_checks=[dict(title="边界")]),
            dict(name="乙站", status="pending", issues=[dict(title="其他站点", status="unjudged")]),
        ])
        before = deepcopy(w._coverage)
        self.assertEqual(w.inspectSite("甲站")["status"], live["sites"]["甲站"])
        w._running = False
        w._active_sources.clear()
        recent = w.siteProgress
        self.assertFalse(recent["archived"])
        self.assertEqual(recent["pending"], 1)
        self.assertEqual(recent["regions"], {"甲地": dict(total=2, done=1, active=0, issues=1)})
        self.assertEqual(recent["sites"]["乙站"]["label"], "未完成")
        info = w.inspectSite("甲站")
        self.assertEqual((info["path"], info["start"], info["end"]), ("", "2026-11-29", "2026-12-05"))
        self.assertEqual((info["pages"], info["failed"], info["status"]["hits"]), (6, 2, 4))
        self.assertEqual([(r["group"], r["url"]) for r in info["issues"]], [("model", "")])
        absent = w.inspectSite("丙站")
        self.assertEqual((absent["status"], absent["issues"], absent["failed"]), ({}, [], 0))
        self.assertEqual(w._coverage, before)
        w._coverage = {}
        self.assertEqual(w.siteProgress, archived)
        self.assertEqual(w.inspectSite("甲站")["path"], report["reportPath"])

    def test_history_keeps_same_week_runs_and_skips_only_unreadable_tasks(self):
        original = dict(name="甲站", status="complete", pages=5, failed_pages=0, counts={"included": 3})
        latest = self.report("latest", [original])
        runtime = dict(original, status="partial", pages=12, failed_pages=2, counts={"included": 7},
                       issues=[dict(status="unjudged", url=HOME + "notice")])
        write_json(self.root / "latest" / "runtime_summary.json", dict(coverage=dict(sources=[runtime])))
        revision = self.report("edited", [original], revision=True)
        truncated = self.report("truncated", [])
        (self.root / "truncated" / "coverage_summary.json").write_text('{"sources":', encoding="utf-8")
        malformed = self.report("malformed", [None])
        other = self.report("other", [dict(name="乙站", status="complete")])
        first = self.report("first", [original])
        first["reportDate"] = "2026-11-28 19:00"
        files = self.files()
        runs = catalogue([latest, revision, truncated, malformed, other, first])["runs"]
        before = deepcopy(runs)
        result = site_history("甲站", runs)
        self.assertEqual((result["name"], result["skipped"]), ("甲站", 2))
        self.assertEqual([(r["path"], r["created"], r["status"], r["pages"], r["failed_pages"],
                           r["counts"]["included"]) for r in result["rows"]], [
            (latest["reportPath"], latest["reportDate"], "partial", 12, 2, 7),
            (first["reportPath"], first["reportDate"], "complete", 5, 0, 3),
        ])
        for row in result["rows"]:
            self.assertEqual((row["name"], row["start"], row["end"]), ("甲站", *WEEK))
            self.assertNotIn("issues", row)
        self.assertEqual([r["path"] for r in site_history("乙站", runs)["rows"]], [other["reportPath"]])
        self.assertEqual(site_history("甲站", runs), result)
        self.assertEqual(runs, before)
        self.assertEqual(self.files(), files)

    def test_history_refreshes_same_path_when_coverage_fingerprint_changes(self):
        report = self.report("rerun", [dict(name="甲站", status="pending", pages=0)])
        runs = catalogue([report])["runs"]
        initial = site_history("甲站", runs)
        self.assertEqual(initial["rows"][0]["status"], "pending")
        write_json(self.root / "rerun" / "coverage_summary.json",
                   dict(sources=[dict(name="甲站", status="complete", pages=11)]))
        report["fingerprint"] = "updated"
        files = self.files()
        refreshed = site_history("甲站", catalogue([report])["runs"])
        self.assertEqual([(row["status"], row["pages"]) for row in refreshed["rows"]], [("complete", 11)])
        self.assertEqual(initial["rows"][0]["pages"], 0)
        self.assertEqual(self.files(), files)


if __name__ == "__main__":
    unittest.main()
