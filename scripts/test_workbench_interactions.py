"""Offline QML regressions. Run: .venv-release-check/bin/python -B scripts/test_workbench_interactions.py"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QObject, Property, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from shiboken6 import delete

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ui_preview as ui


PERIOD = dict(start="2026-11-01", end="2026-11-07")
CURRENT = "memory:current"
PREVIOUS = "memory:previous"
COUNT = 64


def article(i):
    return dict(uid=i, key=f"doc-{i}", reviewKey=f"review-{i}", path=CURRENT,
                title=("目标" if i % 2 == 0 else "其他") + f"文件{i}",
                group="强行业相关", focus="直接相关", region="甲地", source_name="甲机构",
                agency="甲机构", publish_date=PERIOD["end"], date=PERIOD["end"],
                url=f"memory:article-{i}", summary="模拟摘要。" * (320 if i == 12 else 1),
                rule_reason="判定说明。" * 200 if i == 12 else "", number="", kind="通知")


class MemorySources(ui.Sources):
    def __init__(self):
        # Avoid Sources.__init__ (reads the local catalogue), including for hidden panels.
        entries = [dict(name="模拟站点", region="国家", base_url="memory:source")]
        rows = self._rows(entries)
        ui.Rows.__init__(self, rows, list(rows[0]))
        self.source_data = entries
        self.locations = [dict(region="国家", title="模拟地区", city="甲地", lon=100, lat=30, lx=.5, ly=.5)]


class MemoryWorkspace(ui.Workspace):
    def __init__(self):
        super().__init__(MemorySources())
        self._initial_settings = dict(intro_seen=True, reduced_motion=True, use_llm=False)
        before = dict(PERIOD, path=PREVIOUS, created="2026-11-08 10:00", count=COUNT)
        after = dict(PERIOD, path=CURRENT, created="2026-11-08 11:00", count=COUNT)
        docs = [dict(row, terms=row["title"], related=[], versions=[dict(after, **row)])
                for row in map(article, range(COUNT))]
        # Never configure a storage path or call Archive.replace (starts a file comparison).
        self.archive.snapshot.update(documents=docs, latest=after, regions=["甲地"],
                                     agencies=["甲机构"], pairs=[dict(before=before, after=after)])
        self.archive.lookup = {doc["key"]: doc for doc in docs}
        self.publish_diff()

    @Property(str, constant=True)
    def buildLabel(self):
        return "fixture"

    @Slot()
    def refreshReports(self):
        # The tests deliver the two phases of a refresh explicitly. Never scan output/.
        pass

    def publish_diff(self, loading=False):
        rows = [] if loading else [
            dict(key=f"diff-{i}", group="verify", label="待核", title=f"待核文件{i}",
                 source="甲机构", date=PERIOD["end"], oldDate=PERIOD["end"],
                 oldId=i, newId=-1, issueId=-1, reason="模拟记录")
            for i in range(COUNT)
        ]
        self.archive.comparison = dict(index=0, loading=loading, rows=rows)
        if not loading:
            self.archive.comparison.update(before=PREVIOUS, after=CURRENT, sameScope=True)
        self.archive.compared.emit()


class MemoryReview(QObject):
    changed = Signal()
    opened = Signal()
    saved = Signal(str)
    recovered = Signal("QVariantMap")
    error = Signal(str)
    attachmentReady = Signal(int, "QVariantMap")
    busy = Property(bool, lambda self: False, constant=True)
    data = Property("QVariantMap", lambda self: self.report, notify=changed)

    def __init__(self):
        super().__init__()
        self.report = {}

    @Slot(str)
    def load(self, path):
        self.report = dict(PERIOD, path=path, edits=0, total=COUNT,
                           rows=[article(i) for i in range(COUNT)])
        self.changed.emit()
        self.opened.emit()

    @Slot(int, str, str, str, str, str, str, result=int)
    def edit(self, uid, title, day, group, summary, agency, url):
        self.report["rows"][uid].update(title=title, modified=True)
        self.report["edits"] = 1
        self.changed.emit()
        return uid

    @Slot()
    def save(self):
        # A revision is a new report; row indices may change, document keys do not.
        rows = [dict(row, uid=i, modified=False, reviewKey=f"revision-{i}")
                for i, row in enumerate(reversed(self.report["rows"]))]
        self.report.update(path="memory:revision", revision=True, rows=rows, edits=0)
        self.changed.emit()
        self.saved.emit(self.report["path"])


class WorkbenchInteractions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                         QML_DISABLE_DISK_CACHE="1")
        env.start()
        cls.addClassCleanup(env.stop)
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        app_dir = patch.object(ui, "APP_DIR", Path(temp.name))
        app_dir.start()
        cls.addClassCleanup(app_dir.stop)
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.fonts = ui.configure_workspace_fonts(cls.app, ui.ROOT / "assets" / "fonts")

    def setUp(self):
        self.backend = backend = MemoryWorkspace()
        self.review = MemoryReview()
        self.engine = engine = QQmlApplicationEngine()
        self.addCleanup(delete, engine)
        engine.addImageProvider("icons", ui.Icons())
        self.context = dict(preview=backend, workspaceFonts=self.fonts, sources=backend.sources,
                            reportReview=self.review, logModel=ui.SourceFilter(backend.logs),
                            reportModel=ui.SourceFilter(backend.reports))
        for name in ("sourceFilter", "manageFilter", "mapFilter"):
            self.context[name] = ui.SourceFilter(backend.sources)
        for name, value in self.context.items():
            engine.rootContext().setContextProperty(name, value)
        engine.load(QUrl.fromLocalFile(str(ui.UI / "Main.qml")))
        self.assertTrue(engine.rootObjects(), "Main.qml failed to load")
        self.window = engine.rootObjects()[0]
        self.addCleanup(delete, self.window)
        self.window.resize(1020, 740)
        QTest.qWait(50)

    def find(self, name):
        obj = self.window.findChild(QObject, name)
        if obj is not None:
            return obj
        # ListView delegates can have a visual parent but no QObject parent.
        pending = [self.window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail(f"Missing {name}")

    def qml(self, expression):
        expr = QQmlExpression(QQmlEngine.contextForObject(self.window), self.window, expression)
        value, _ = expr.evaluate()
        self.assertFalse(expr.hasError(), expr.error().toString())
        QTest.qWait(40)
        return value

    def click(self, name):
        item = self.find(name)
        self.assertTrue(item.isVisible() and item.isEnabled(), f"{name} not actionable")
        point = item.mapToScene(item.boundingRect().center()).toPoint()
        self.assertTrue(self.window.contentItem().boundingRect().contains(point), name)
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(50)

    def open_review(self, uid=0, path=CURRENT):
        self.qml(f'root.showReview("{path}", {uid})')
        self.assertTrue(self.find("reviewPane").isVisible())

    def edit_current(self):
        self.click("reviewEdit")
        field = self.find("editReviewTitle")
        field.setProperty("text", field.property("text") + "修订")
        self.click("reviewCommit")
        self.assertTrue(self.find("reviewPane").property("dirty"))

    def test_native_close_preserves_unapplied_drafts(self):
        self.open_review()
        for control, field in (("reviewEdit", "editReviewTitle"), ("reviewNote", "noteText")):
            with self.subTest(dialog=control):
                self.click(control)
                self.find(field).setProperty("text", "尚未保存的草稿")
                self.assertFalse(self.window.close())
                self.assertTrue(self.qml("discardDialog.visible"))
                self.qml("discardDialog.reject()")
                self.assertTrue(self.window.isVisible())
                self.assertEqual(self.find(field).property("text"), "尚未保存的草稿")
                self.qml("reviewPane.closeDrafts()")

    def test_cancel_navigation_keeps_original_return_target(self):
        self.click("homeCompare")
        self.open_review()
        self.edit_current()
        self.qml("root.navigate(2)")
        self.assertTrue(self.qml("discardDialog.visible"))
        self.qml("discardDialog.reject()")
        self.assertTrue(self.find("reviewPane").property("dirty"))
        self.click("reviewSave")
        self.assertFalse(self.find("reviewPane").property("dirty"))
        self.click("reviewBack")
        self.assertTrue(self.find("comparePane").isVisible())
        self.assertFalse(self.find("documentLibrary").isVisible(), "Two pages visible after Cancel")
        self.assertEqual(self.window.property("page"), 4)

    def test_resume_waits_for_long_article_layout(self):
        self.open_review(12)
        reader = self.find("reviewReader").property("contentItem")
        self.assertGreater(reader.property("contentHeight") - reader.height(), 350)
        reader.setProperty("contentY", 350)
        self.click("reviewBack")
        self.assertAlmostEqual(self.backend.archive.position(CURRENT)["offset"], 350, delta=2)
        self.open_review(0, PREVIOUS)
        self.assertLess(reader.property("contentHeight"), reader.height())
        self.click("reviewBack")
        self.click("homeReview")
        self.assertEqual(self.qml("reviewPane.entry.key"), "doc-12")
        QTest.qWait(100)  # Let the deferred scroll restoration finish after text reflow.
        self.assertAlmostEqual(reader.property("contentY"), 350, delta=2)

    def test_resume_reopens_evidence(self):
        self.open_review(12)
        self.qml("reviewPane.detailsOpen = true")
        self.click("reviewBack")
        self.open_review(-1)
        self.assertEqual(self.qml("reviewPane.entry.key"), "doc-12")
        self.assertTrue(self.find("reviewPane").property("detailsOpen"))

    def test_missing_topic_filter_never_broadens_results(self):
        self.qml("root.navigate(2)")
        listing = self.find("libraryResults")
        self.qml('library.openTopic({region:"甲地", agency:"甲机构", query:"目标"})')
        self.assertEqual(listing.property("count"), COUNT // 2)
        for key in ("agency", "region"):
            with self.subTest(missing=key):
                self.qml(f'library.openTopic({{{key}:"失效条件", query:"目标"}})')
                self.assertEqual(listing.property("count"), 0, f"Missing {key} treated as unrestricted")
                self.assertEqual(self.qml(f"library.criteria.{key}"), "失效条件")
        self.qml("library.openTopic({})")
        self.assertEqual(listing.property("count"), COUNT)

    def test_save_preserves_reviewed_document_after_reordering(self):
        self.open_review(24)
        self.edit_current()
        self.click("reviewSave")
        self.assertTrue(self.review.report["revision"])
        self.assertEqual(self.qml("reviewPane.entry.key"), "doc-24")

    def test_same_pair_refresh_preserves_diff_and_undo(self):
        self.click("homeCompare")
        self.find("compareItems").setProperty("currentIndex", 34)
        self.click("confirmDiff")
        self.assertEqual(self.qml("comparison.row.key"), "diff-35")
        self.assertTrue(self.find("undoCompare").isVisible())
        self.open_review(35, PREVIOUS)
        self.edit_current()
        self.click("reviewSave")
        self.backend.publish_diff(loading=True)
        QTest.qWait(30)
        self.backend.publish_diff()
        self.click("reviewBack")
        with self.subTest(state="selection"):
            self.assertEqual(self.qml("comparison.row.key"), "diff-35")
        with self.subTest(state="undo"):
            self.click("undoCompare")
            self.assertEqual(self.qml("comparison.row.key"), "diff-34")

    def test_edit_keeps_matching_query_and_selection(self):
        self.open_review()
        search = self.find("reviewSearch")
        search.setProperty("text", "目标")
        QTest.qWait(40)
        listing = self.find("reviewItems")
        self.assertEqual(listing.property("count"), COUNT // 2)
        listing.setProperty("currentIndex", 10)
        self.edit_current()
        self.assertEqual(search.property("text"), "目标")
        self.assertEqual(listing.property("count"), COUNT // 2)
        self.assertEqual(self.qml("reviewPane.entry.key"), "doc-20")

    def test_unstar_keeps_place_in_favorites(self):
        archive = self.backend.archive
        archive.state["marks"] = {doc["key"]: {"star": "yes"} for doc in archive.snapshot["documents"]}
        archive.marksChanged.emit()
        archive.favoritesChanged.emit()
        self.qml("root.navigate(2)")
        self.click("libraryStars")
        listing = self.find("libraryResults")
        self.assertEqual(listing.property("count"), COUNT)
        listing.positionViewAtIndex(29, 1)  # ListView.Center
        QTest.qWait(50)
        start = listing.property("contentY") - listing.property("originY")
        row_height = listing.property("contentHeight") / COUNT
        self.assertGreater(start, listing.height())
        self.click("libraryStar29")
        self.assertEqual(listing.property("count"), COUNT - 1)
        end = listing.property("contentY") - listing.property("originY")
        self.assertAlmostEqual(end, start, delta=row_height + 1,
                               msg="Unstarring should move the list by at most one row")

    def test_attachment_search_rechecks_each_page(self):
        self.open_review()
        viewer = self.find("documentViewer")
        texts = ("命中一", "另有命中二", "无结果")
        viewer.display(dict(kind="附件", pages=[dict(label=str(i), text=t) for i, t in enumerate(texts, 1)]))
        viewer.open()
        QTest.qWait(50)
        self.find("findInDocument").setProperty("text", "命中")
        QTest.qWait(30)
        body = self.find("documentText")
        self.assertEqual(body.property("selectedText"), "命中")
        self.click("nextAttachmentPage")
        self.assertEqual(body.property("text"), "另有命中二")
        self.assertEqual(body.property("selectedText"), "命中", "Page two contains the query")
        self.click("nextAttachmentPage")
        self.assertFalse(body.property("selectedText"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
