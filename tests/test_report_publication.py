import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import main
from gov_report import report
from gov_report.date_utils import resolve_date_range
from gov_report.task_state import TaskState


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.start, self.end = resolve_date_range(start_date="2026-11-22", end_date="2026-11-28")
        self.record = dict(title="测试政策通知", source_name="甲站", publish_date="2026-11-23",
                           category="政策文件", url="https://example.gov.cn/article", summary="初版",
                           attachments=[dict(name="附图", url="https://example.gov.cn/a.png", local_path="")])
        self.checkpoint = self.root / "runtime" / "task.sqlite3"

    def collect(self, *, resume=False, downloads=False, local_checkpoint=False, broken_download=False):
        args = ["main.py", "--no-cache", "--no-llm", "--progress-json", "--output-root", str(self.root),
                "--start-date", "2026-11-22", "--end-date", "2026-11-28"]
        if not local_checkpoint:
            args += ["--resume-task" if resume else "--task-state", str(self.checkpoint)]
        if downloads:
            args.append("--download-attachments")

        def crawl(crawler, *args, **kwargs):
            state = crawler.task_state
            state.put("source", "甲站", "state", dict(finished=True))
            state.put("candidate", "甲站", self.record["url"],
                      dict(status="included", item=self.record, record=self.record))
            state.put("candidate", "甲站", "other", dict(status="excluded", reason=self.record["summary"]))
            return state.records()

        def download(url, folder, filename_hint):
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / "附图.png"
            target.write_bytes(self.record["summary"].encode())
            if broken_download:
                raise OSError("transfer interrupted")
            return target

        self.stdout = io.StringIO()
        with (patch.object(sys, "argv", args), redirect_stdout(self.stdout),
              patch.object(main, "load_sources", return_value=[dict(name="甲站")]),
              patch.object(main, "load_keywords", return_value={}),
              patch.object(main, "read_manual_urls", return_value=[]),
              patch.object(main.GovCrawler, "crawl", new=crawl),
              patch("gov_report.http.HttpClient.download", side_effect=download)):
            main.main()
        events = [json.loads(line.split(" ", 1)[1]) for line in self.stdout.getvalue().splitlines()
                  if line.startswith("@@GOV_PROGRESS ")]
        self.assertEqual([event["event"] for event in events[-2:]], ["report_ready", "completed"])
        self.assertEqual(events[-2]["paths"], events[-1]["paths"])
        paths = {key: Path(value) for key, value in events[-1]["paths"].items()}
        self.assertTrue(all(path.is_file() for path in paths.values()))
        self.assertNotIn(".review-publish-", self.stdout.getvalue())
        return paths

    def seed(self):
        self.paths = self.collect(downloads=True)
        self.folder = self.paths["pdf"].parent
        for name in ("备忘.txt", "其他周报.pdf", "review-previous/修订版.pdf",
                     "review-previous/data.json", "images/logo.png", "attachments/私人文件.pdf"):
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"untouched")
        self.previous = self.snapshot()
        self.record["summary"] = "恢复后的二版"

    def snapshot(self):
        return {p.relative_to(self.folder): p.read_bytes() for p in self.folder.rglob("*")
                if p.is_file() and "attempts" not in p.parts}

    def assert_rolled_back(self):
        self.assertEqual(self.snapshot(), self.previous)
        self.assertNotIn('"report_ready"', self.stdout.getvalue())
        self.assertNotIn('"completed"', self.stdout.getvalue())
        self.assertEqual(TaskState(self.checkpoint).records()[0]["summary"], self.record["summary"])
        self.assertEqual(len(list((self.folder / "attempts").glob("*/changes.json"))), 1)

    def test_resume_delivers_matching_files_and_keeps_older_attachments_and_revisions(self):
        self.seed()
        old_download = Path(read(self.paths["json"])[0]["attachments"][0]["local_path"])
        with patch("main.os.link", side_effect=OSError("volume without hard links")):
            paths = self.collect(resume=True, downloads=True)
        self.assertEqual(paths, self.paths)
        self.assertTrue(paths["pdf"].read_bytes().startswith(b"%PDF-"))
        self.assertNotEqual(paths["pdf"].read_bytes(), self.previous[Path(paths["pdf"].name)])
        for key in ("docx", "xlsx"):
            with ZipFile(paths[key]) as archive:
                self.assertIsNone(archive.testzip())
        record = read(paths["json"])[0]
        self.assertEqual(record["summary"], self.record["summary"])
        self.assertEqual(record["attachments"], read(self.folder / "attachment_downloads.json")[0]["attachments"])
        new_download = Path(record["attachments"][0]["local_path"])
        self.assertNotEqual(old_download, new_download)
        self.assertEqual(new_download.parts[0], "attachments")
        self.assertEqual((self.folder / new_download).read_bytes(), self.record["summary"].encode())
        self.assertEqual((self.folder / old_download).read_bytes(), "初版".encode())
        for name, data in self.previous.items():
            if data == b"untouched":
                self.assertEqual((self.folder / name).read_bytes(), data)
        runtime = read(self.folder / "runtime_summary.json")
        self.assertEqual(runtime["coverage"], read(self.folder / "coverage_summary.json"))
        self.assertEqual(read(self.folder / "rejected_candidates.json")[0]["reason"], self.record["summary"])
        attempt = self.folder / "attempts" / runtime["attempt_id"]
        self.assertEqual(read(attempt / "runtime_summary.json"), runtime)
        self.assertEqual((attempt / "previous_runtime_summary.json").read_bytes(),
                         self.previous[Path("runtime_summary.json")])
        self.collect(resume=True)
        self.assertFalse((self.folder / "attachment_downloads.json").exists())
        self.assertTrue((self.folder / old_download).exists())
        self.assertTrue((self.folder / new_download).exists())

    def test_export_or_log_failure_preserves_every_published_byte_and_checkpoint_progress(self):
        self.seed()
        for function in ("gov_report.report.export_excel", "gov_report.report.export_pdf_direct",
                         "gov_report.crawler.GovCrawler.write_log"):
            with self.subTest(function=function), patch(function, side_effect=OSError("full disk")):
                with self.assertRaisesRegex(OSError, "full disk"):
                    self.collect(resume=True, downloads=True)
                self.assert_rolled_back()

    def test_partial_download_is_a_warning_and_never_published_as_a_complete_image(self):
        self.seed()
        original = list((self.folder / "attachments").rglob("*.png"))
        self.collect(resume=True, downloads=True, broken_download=True)
        self.assertEqual(list((self.folder / "attachments").rglob("*.png")), original)
        self.assertIn("附件下载失败", self.stdout.getvalue())
        self.assertEqual(read(self.paths["json"])[0]["attachments"][0]["local_path"], "")
        self.assertEqual(read(self.folder / "attachment_downloads.json")[0]["attachments"][0]["local_path"], "")

    def test_locked_previous_files_and_failed_final_rename_restore_the_entire_edition(self):
        self.seed()
        replace = os.replace
        for locked, installing in ((self.paths["pdf"], False), (self.paths["xlsx"], False),
                                   (self.paths["pdf"], True)):
            def blocked(src, dest):
                if ((not installing and Path(src) == locked) or
                        (installing and Path(dest) == locked and Path(src).parent.name == "new")):
                    raise PermissionError("sharing violation")
                replace(src, dest)

            with (self.subTest(locked=locked, installing=installing),
                  patch("gov_report.report.os.replace", side_effect=blocked),
                  patch("gov_report.report.time.sleep")):
                with self.assertRaisesRegex(PermissionError, "sharing violation"):
                    self.collect(resume=True)
                self.assert_rolled_back()

    def test_lock_during_rollback_retains_backup_for_next_recovery(self):
        self.seed()
        replace = os.replace

        def blocked(src, dest):
            if Path(dest) == self.paths["pdf"] or (Path(dest) == self.paths["xlsx"] and Path(src).parent.name == "old"):
                raise PermissionError("sharing violation")
            replace(src, dest)

        with (patch("gov_report.report.os.replace", side_effect=blocked),
              patch("gov_report.report.time.sleep"), self.assertRaisesRegex(OSError, "备份保留")):
            self.collect(resume=True)
        self.assertFalse(self.paths["pdf"].exists())
        journal, = self.folder.glob(".review-publish-*/pending.json")
        self.assertEqual((journal.parent / "old" / self.paths["pdf"].name).read_bytes(),
                         self.previous[Path(self.paths["pdf"].name)])
        # Recovery runs before the next attempt snapshots its previous files.
        with patch("gov_report.report.export_excel", side_effect=OSError("next export failed")):
            with self.assertRaisesRegex(OSError, "next export failed"):
                self.collect(resume=True)
        self.assert_rolled_back()

    def test_forced_exit_before_and_after_pdf_commit_is_recoverable(self):
        self.seed()
        worker = """
import os, sys
from pathlib import Path
from gov_report import report
from gov_report.date_utils import resolve_date_range
folder = Path(sys.argv[1])
original = os.replace
def interrupted(source, target):
    original(source, target)
    if Path(target) == folder / sys.argv[2]:
        os._exit(27)
os.replace = interrupted
start, end = resolve_date_range(start_date="2026-11-22", end_date="2026-11-28")
report.export_all([], folder, start, end, {})
"""
        for key in ("json", "pdf"):
            with self.subTest(key=key):
                done = subprocess.run([sys.executable, "-B", "-c", worker, str(self.folder), self.paths[key].name],
                                      cwd=Path(main.__file__).parent, timeout=30, capture_output=True)
                self.assertEqual(done.returncode, 27, done.stderr)
                self.assertEqual(self.paths["pdf"].exists(), key == "pdf")
                report.recover_publication(self.folder, self.start, self.end)
                self.assertFalse(list(self.folder.glob(".review-publish-*")))
                if key == "json":
                    self.assertEqual(self.snapshot(), self.previous)
                else:
                    self.assertEqual(read(self.paths["json"]), [])
                    self.assertTrue(self.paths["pdf"].read_bytes().startswith(b"%PDF-"))

    def test_transient_windows_lock_retries_and_does_not_replace_an_unrelated_file(self):
        self.seed()
        replace = os.replace
        failures = []

        def busy_once(src, dest):
            if Path(src) == self.paths["pdf"] and not failures:
                failures.append(src)
                raise PermissionError("temporarily busy")
            replace(src, dest)

        with patch("gov_report.report.os.replace", side_effect=busy_once):
            self.collect(resume=True)
        self.assertEqual(len(failures), 1)
        self.assertEqual(read(self.paths["json"])[0]["summary"], self.record["summary"])
        self.assertEqual((self.folder / "其他周报.pdf").read_bytes(), b"untouched")

    def test_failed_first_export_keeps_local_checkpoint_without_partial_report(self):
        with patch("gov_report.report.export_docx", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.collect(local_checkpoint=True)
        checkpoint, = self.root.rglob("task.sqlite3")
        self.assertTrue(TaskState(checkpoint).records())
        self.assertFalse(list(self.root.rglob("*.pdf")))
        self.assertFalse((checkpoint.parent / "data.json").exists())
        self.checkpoint = checkpoint
        self.assertEqual(self.collect(resume=True)["pdf"].parent, checkpoint.parent)

    def test_direct_export_rejects_incomplete_files_before_moving_the_old_report(self):
        self.seed()

        def truncated(records, path, *args):
            path.write_bytes(b"%PDF-1.4\ntruncated")

        for writer in ("export_excel", "export_docx", "export_pdf_direct"):
            with self.subTest(writer=writer), patch.object(report, writer, side_effect=truncated):
                with self.assertRaises(ValueError):
                    report.export_all([self.record], self.folder, self.start, self.end, {})
                self.assertEqual(self.snapshot(), self.previous)

    def test_directory_collision_does_not_move_or_remove_user_files(self):
        self.seed()
        occupied = self.paths["xlsx"]
        occupied.rename(self.folder / "保留原表.xlsx")
        occupied.mkdir()
        (occupied / "private.pdf").write_bytes(b"not a generated file")
        self.previous = self.snapshot()
        with self.assertRaisesRegex(ValueError, "普通文件"):
            self.collect(resume=True)
        self.assert_rolled_back()

