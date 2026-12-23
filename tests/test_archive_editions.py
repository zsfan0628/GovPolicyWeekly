import json
import tempfile
import threading
import time
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gov_report.archive import Archive, catalogue
from gov_report.review import read_json, read_records


class ArchiveEditionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = Archive(None)
        self.archive.configure(self.root / "preferences")
        shared = "https://example.test/shared"
        self.new = self.report("new", "28", [dict(title="Current", url=shared, attachments=[{}])])
        self.old = self.report("old", "21", [
            dict(title="First", url=shared, publish_date="2026-11-16",
                 attachments=[dict(name="A", local_path=""), dict(name="B")]),
            dict(title="Second", publish_date="2026-11-20", attachment_note="No files"),
            dict(title="Third", url=shared, publish_date="2026-11-18", attachments=None),
        ], revision=True)
        self.empty = self.report("empty", "14", [])

    def report(self, name, end, records, revision=False):
        folder = self.root / name
        folder.mkdir()
        pdf = folder / f"测试周报_2026-11-{int(end)-6:02d}_至_2026-11-{end}.pdf"
        pdf.write_bytes(b"test")
        (folder / "data.json").write_text(json.dumps(records), encoding="utf-8")
        return dict(reportPath=str(pdf), reportDate=name, reviewable=True, records=read_records(folder),
                    revision=revision, fingerprint=name)

    def test_editions_keep_file_order_on_ties_without_changing_runs_or_pairs(self):
        revision = self.report("revision", "28", [], revision=True)
        original = self.report("original", "28", [])
        skipped = dict(self.new, reviewable=False)
        reports = [skipped, self.old, revision, self.empty, self.new, original]
        data = catalogue(reports)
        self.assertEqual([item["created"] for item in data["editions"]],
                         ["revision", "new", "original", "old", "empty"])
        self.assertEqual(data["editions"][0], data["latest"])
        self.assertTrue(all(item.keys() == data["latest"].keys() for item in data["editions"]))
        self.assertEqual([item["created"] for item in data["runs"]], ["empty", "new", "original"])
        self.assertEqual(data["pairs"], [dict(before=data["runs"][2], after=data["runs"][1])])
        self.assertEqual(catalogue([])["editions"], [])

    def test_revision_matches_standalone_latest_without_changing_the_main_snapshot(self):
        coverage = dict(total=2, sources=[
            dict(name="A", issues=[dict(status="unjudged")]),
            dict(name="B", details=[dict(status="failed", column="News")])])
        (self.root / "old" / "runtime_summary.json").write_text(json.dumps(dict(coverage=coverage)), encoding="utf-8")
        (self.root / "old" / "coverage_summary.json").write_text('{"total": 9}', encoding="utf-8")
        expected = catalogue([self.old])
        snapshot = catalogue([self.new, self.old])
        before = deepcopy(snapshot)
        archive = self.archive
        archive.replace(snapshot)
        self.assertEqual(archive.edition, {})
        self.assertEqual(snapshot["recent"][0]["attachmentCount"], 1)
        doc = next(d for d in snapshot["documents"] if d["title"] == "Current")
        self.assertEqual(doc["attachmentCount"], 1)
        self.assertEqual([v["attachmentCount"] for v in doc["versions"]], [1, 2, 0])
        reads = []
        def read(path, default):
            reads.append((path, threading.get_ident()))
            return read_json(path, default)

        events = []
        archive.editionChanged.connect(lambda: events.append(archive.edition.get("loading")))
        with patch("gov_report.archive.read_json", side_effect=read):
            archive.chooseEdition(self.old["reportPath"])
            self.assertTrue(archive.edition["loading"])
            self.assertEqual(archive.edition["latest"], expected["latest"])
            deadline = time.monotonic() + 3
            while archive.edition["loading"] and time.monotonic() < deadline:
                QTest.qWait(10)
        self.assertEqual(events, [True, False])
        self.assertEqual([p for p, _ in reads], [self.root / "old" / "runtime_summary.json"])
        self.assertNotEqual(reads[0][1], threading.get_ident())
        self.assertEqual(archive.edition, dict(loading=False, **{
            k: expected[k] for k in ("latest", "recent", "sites", "issues", "unavailable")}))
        self.assertEqual([r["uid"] for r in archive.edition["issues"]], [-2, -3])
        self.assertEqual([(r["uid"], r["attachmentCount"]) for r in archive.edition["recent"]],
                         [(0, 2), (1, 0), (2, 0)])
        self.assertEqual(archive.content, before)
        archive.replace(catalogue([self.new]))
        self.assertEqual(archive.edition, {})
        self.assertEqual(events, [True, False, None])

    def test_only_exact_known_old_paths_load_and_missing_coverage_is_not_success(self):
        archive = self.archive
        archive.replace(catalogue([self.new, self.empty]))
        with patch("gov_report.archive.threading") as threads:
            archive.chooseEdition(self.empty["reportPath"])
            threads.Thread.call_args.kwargs["target"]()
            self.assertEqual(archive.edition, dict(latest=archive.content["editions"][1], loading=False,
                                                  recent=[], sites=0, issues=[], unavailable=True))
            pdf = Path(self.empty["reportPath"])
            alias = pdf.parent / ".." / pdf.parent.name / pdf.name
            for path in (self.old["reportPath"], str(alias), self.new["reportPath"], ""):
                archive.chooseEdition(path)
                self.assertEqual(archive.edition, {})
            threads.Thread.assert_called_once()

    def test_queued_results_cannot_restore_an_older_selection_or_snapshot(self):
        archive = self.archive
        archive.replace(catalogue([self.new, self.old, self.empty]))
        with patch("gov_report.archive.threading") as threads:
            for reset in ("switch", "clear", "latest", "configure", "replace"):
                with self.subTest(reset=reset):
                    archive.chooseEdition(self.old["reportPath"])
                    # Finish the read, but let the queued Qt signal arrive only after the change.
                    worker = threading.Thread(target=threads.Thread.call_args.kwargs["target"])
                    worker.start()
                    worker.join(3)
                    self.assertFalse(worker.is_alive())
                    self.assertTrue(archive.edition["loading"])
                    if reset == "switch":
                        archive.chooseEdition(self.empty["reportPath"])
                        threads.Thread.call_args.kwargs["target"]()
                    elif reset == "configure":
                        archive.configure(self.root / "other")
                    elif reset == "replace":
                        archive.replace(catalogue([self.new, dict(self.old, fingerprint="changed")]))
                    else:
                        archive.chooseEdition(self.new["reportPath"] if reset == "latest" else "")
                    self.app.processEvents()
                    if reset == "switch":
                        self.assertEqual(archive.edition["latest"]["path"], self.empty["reportPath"])
                    elif reset == "replace":
                        self.assertTrue(archive.edition["loading"])
                        threads.Thread.call_args.kwargs["target"]()
                        self.assertEqual(archive.edition["latest"]["fingerprint"], "changed")
                        self.assertFalse(archive.edition["loading"])
                    else:
                        self.assertEqual(archive.edition, {})
