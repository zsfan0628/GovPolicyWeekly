import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gov_report.archive import Archive


class Owner(QObject):
    toast = Signal(str)


class ArchiveConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "reading.json"
        self.owner = Owner()
        self.notices = []
        self.owner.toast.connect(self.notices.append)

    def open_archive(self):
        archive = Archive(self.owner)
        archive.configure(self.root)
        return archive

    def test_stale_writers_merge_fields_and_do_not_resurrect_deleted_marks(self):
        first, second = self.open_archive(), self.open_archive()
        first.mark("doc", "note", "核对执行日期")
        second.mark("doc", "read", "yes")
        first.mark("other", "star", "yes")
        second.mark("doc", "review", "done")
        self.assertEqual(self.open_archive().marks, {
            "doc": {"note": "核对执行日期", "read": "yes", "review": "done"},
            "other": {"star": "yes"},
        })
        first.mark("doc", "note", "")
        first.mark("other", "star", "")
        second.mark("doc", "star", "yes")
        self.assertEqual(self.open_archive().marks, {"doc": {"read": "yes", "review": "done", "star": "yes"}})
        self.assertFalse(self.notices)

    def test_topics_merge_user_intent_and_positions_stay_per_report(self):
        first, second = self.open_archive(), self.open_archive()
        topic = {"label": "甲", "query": "甲"}
        another = {"label": "乙", "query": "乙"}
        first.toggleTopic(topic)
        second.toggleTopic(topic)
        self.assertEqual(self.open_archive().topics, [topic])
        first.remember("one.pdf", {"key": "a", "offset": 5})
        second.remember("two.pdf", {"key": "b", "offset": 8})
        first.toggleTopic(topic)
        second.toggleTopic(topic)
        first.toggleTopic(another)
        second.mark("doc", "read", "yes")
        saved = self.open_archive()
        self.assertEqual(saved.topics, [another])
        self.assertEqual(saved.position("one.pdf"), {"key": "a", "offset": 5})
        self.assertEqual(saved.position("two.pdf"), {"key": "b", "offset": 8})

    def test_imported_changes_notify_only_affected_views(self):
        first, second = self.open_archive(), self.open_archive()
        events = []
        for name in ("marks", "favorites", "decisions", "topics", "positions"):
            getattr(second, name + "Changed").connect(lambda n=name: events.append(n))
        first.mark("doc", "star", "yes")
        first.mark("doc", "review", "later")
        first.toggleTopic({"label": "甲"})
        first.remember("one.pdf", {"key": "a"})
        second.mark("doc", "read", "yes")
        self.assertCountEqual(events, ["marks", "favorites", "decisions", "topics", "positions"])
        events.clear()
        second.mark("doc", "note", "新批注")
        self.assertEqual(events, ["marks"])

    def test_lock_contention_defers_then_replays_on_fresh_state(self):
        first, second = self.open_archive(), self.open_archive()
        lock = QLockFile(str(self.path) + ".lock")
        self.assertTrue(lock.tryLock(0))
        try:
            start = time.monotonic()
            first.mark("doc", "note", "等锁")
            self.assertLess(time.monotonic() - start, 0.5)
            self.assertEqual(first.marks["doc"]["note"], "等锁")
            self.assertFalse(self.path.exists())
        finally:
            lock.unlock()
        second.mark("doc", "star", "yes")
        deadline = time.monotonic() + 2
        while not first.favorites and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual(self.open_archive().marks["doc"], {"note": "等锁", "star": "yes"})
        self.assertFalse(self.notices)

    def test_failed_write_preserves_disk_and_only_replays_pending_edits(self):
        first, second = self.open_archive(), self.open_archive()
        first.mark("doc", "star", "yes")
        before = self.path.read_bytes()
        with patch.object(Archive, "_write_state", side_effect=OSError):
            first.mark("doc", "note", "保留批注")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.notices)
        second.mark("doc", "star", "")
        first.remember("one.pdf", {"key": "doc"})
        self.assertEqual(self.open_archive().marks, {"doc": {"note": "保留批注"}})

    def test_corrupt_input_is_backed_up_before_recovery(self):
        archive = self.open_archive()
        archive.mark("doc", "note", "旧批注")
        damaged = b'{"marks":{"doc":{"note":"partial'
        self.path.write_bytes(damaged)
        with patch.object(Archive, "_write_state", side_effect=OSError):
            archive.mark("other", "read", "yes")
        self.assertEqual(self.path.read_bytes(), damaged)
        archive.mark("doc", "star", "yes")
        backup, = self.root.glob("reading.corrupt-*.json")
        self.assertEqual(backup.read_bytes(), damaged)
        self.assertIn(backup.name, self.notices[-1])
        self.assertEqual(self.open_archive().marks, {
            "doc": {"note": "旧批注", "star": "yes"}, "other": {"read": "yes"},
        })

    def test_legacy_bom_and_unknown_fields_survive_partial_damage(self):
        legacy = {"marks": {"a": {"note": "旧批注", "extra": 1}, "invalid": None},
                  "topics": [{"label": "专题"}, None], "future": {"value": 42}}
        self.path.write_text(json.dumps(legacy), encoding="utf-8-sig")
        original = self.path.read_bytes()
        archive = self.open_archive()
        self.assertEqual(self.path.read_bytes(), original)
        archive.mark("a", "read", "yes")
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["future"], legacy["future"])
        self.assertEqual(saved["marks"], {"a": {"note": "旧批注", "extra": 1, "read": "yes"}})
        self.assertEqual(saved["topics"], [{"label": "专题"}])
        backup, = self.root.glob("reading.corrupt-*.json")
        self.assertEqual(backup.read_bytes(), original)

    def test_disabled_storage_is_in_memory_only(self):
        archive = Archive(None)
        archive.mark("doc", "star", "yes")
        archive.toggleTopic({"label": "专题"})
        archive.remember("one.pdf", {"key": "a"})
        self.assertEqual(archive.favorites, {"doc": True})
        self.assertEqual(archive.topics, [{"label": "专题"}])
        self.assertEqual(archive.position("one.pdf"), {"key": "a"})
        self.assertFalse(self.path.exists())
