"""Offline acceptance: .venv-release-check/bin/python -B scripts/test_workbench.py"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QDesktopServices, QInputMethodEvent
from PySide6.QtTest import QTest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ui_preview as ui
from gov_report.desktop import DesktopController, SettingsStore
from gov_report.task_state import TaskState


SITE = "测试市发展局"
BASE = "https://workbench.invalid"
PERIOD = "2026-11-22_至_2026-11-28"
QUERY = "储能 示范"
TITLE = "关于开展储能示范项目申报的通知"
OLD_CLAUSE = "每家单位限报一个项目。"
NEW_CLAUSE = "每家单位限报两个项目。"
INTRO = "申报材料须加盖公章。"
ATTACHMENT = dict(name="项目申报表.pdf", url=BASE + "/form.pdf")
NOTE = "已核实申报名额，周一跟进。"


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def article(slug, title, day="2026-11-25", **fields):
    return dict(title=title, url=f"{BASE}/{slug}.html", publish_date=day, source_name=SITE,
                region="国家", focus="直接相关", category="政策文件", **fields)


def make_reports(root):
    def report(name, order, rows, period=PERIOD, body=""):
        folder = root / "output" / name
        folder.mkdir(parents=True)
        pdf = folder / f"测试周报_{period}.pdf"
        pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")  # Only the catalogue reads the PDF filename and stat.
        stamp = 1796000000 + order * 3600
        os.utime(pdf, (stamp, stamp))
        if body:
            row = next(r for r in rows if r["title"] == TITLE)
            row["content_hash"] = hashlib.sha1(body.encode()).hexdigest()
            task = TaskState(root / "runtime" / name / "task.sqlite3", dict(output_dir=str(folder)))
            task.put("candidate", SITE, row["url"], dict(status="included", record=row,
                     item=dict(url=row["url"]), article=dict(url=row["url"], text=body)))
        write_json(folder / "data.json", rows)
        write_json(folder / "coverage_summary.json", dict(total=1, sources=[dict(name=SITE, status="complete")]))
        return str(pdf)

    report("previous", 0, [article("previous", "储能设备备案指引", "2026-11-20", summary="上期指引。")],
           period="2026-11-15_至_2026-11-21")
    before = report("first", 1, [
        article("notice", TITLE, summary="公布申报条件。"),
        article("missing", "园区建设计划", summary="园区建设安排。"),
    ], body=INTRO + OLD_CLAUSE)
    # The repeated URL deliberately has a different row number in each task.
    after = report("second", 2, [
        article("added", "示范园区项目公示", summary="公示项目名单。"),
        article("notice", TITLE, summary="更新申报条件。", attachments=[ATTACHMENT]),
        article("next", "产业发展规划", summary="明确年度目标。"),
    ], body=INTRO + NEW_CLAUSE)
    return before, after


def run_checks(app, window, backend, sources, source_filter, root, warnings, *, paths):
    archive = backend.archive
    before, after = paths

    def wait_for(condition, description):
        deadline = time.monotonic() + 5
        while not condition():
            if time.monotonic() >= deadline:
                raise AssertionError(f"Timed out: {description}; toast={window.property('toastText')!r}; "
                                     f"warnings={warnings}; log={backend.logs.rows[-3:]}")
            QTest.qWait(25)
            time.sleep(.015)  # Let Python workers read the report and its SQLite checkpoint.

    def find(name):
        obj = window.findChild(QObject, name)
        if obj is not None:
            return obj
        # ListView and Repeater delegates may only be in the visual tree.
        pending = [window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        raise AssertionError(f"Missing control: {name}")

    def click(name):
        item = find(name)
        assert item.isVisible() and item.isEnabled(), f"{name} is not actionable"
        # Opening a report reparents the action bar. Its old position can
        # survive until the next Qt Quick polish pass on Windows.
        previous = None

        def settled():
            nonlocal previous
            center = item.mapToScene(item.boundingRect().center()).toPoint()
            stable = previous == center and item.width() > 0 and item.height() > 0
            previous = center
            return stable

        wait_for(settled, "layout: " + name)
        view = find("reviewReader").property("contentItem")
        if view.isAncestorOf(item):
            y = item.mapToItem(view, item.boundingRect().center()).y()
            if not 0 <= y < view.height():
                maximum = max(0, view.property("contentHeight") - view.height())
                offset = view.property("contentY") + y - view.height() / 2
                view.setProperty("contentY", min(maximum, max(0, offset)))
                wait_for(settled, "scroll: " + name)
            assert 0 <= item.mapToItem(view, item.boundingRect().center()).y() < view.height(), name
        point = item.mapToScene(item.boundingRect().center()).toPoint()
        assert window.contentItem().boundingRect().contains(point), f"{name} outside window at {point}"
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(50)

    def enter(name, text):
        click(name)
        field = find(name)
        assert field.hasActiveFocus(), f"{name} did not receive focus"
        event = QInputMethodEvent()
        event.setCommitString(text)
        app.sendEvent(field, event)
        QTest.qWait(50)
        assert field.property("text") == text, name

    def check_review():
        wait_for(lambda: find("reviewPane").isVisible() and find("reviewPane").isEnabled(), "open review")
        assert find("reviewTitle").property("text") == TITLE
        assert find("reviewItems").property("currentIndex") == 1
        assert find("reviewPane").property("report")["path"] == after

    def read_document(button, expected):
        click(button)
        viewer = find("documentViewer")
        wait_for(lambda: viewer.property("opened") and not viewer.property("pending"), button)
        assert find("documentText").property("text") == expected, button
        click("closeDocument")
        wait_for(lambda: not viewer.property("visible"), "close document")

    try:
        wait_for(lambda: len(backend.reports.rows) == 3 and not archive.diff["loading"], "index three reports")
        assert find("homePane").isVisible() and find("homeArticles").property("count") == 3
        assert archive.content["latest"]["path"] == after
        assert len(archive.content["pairs"]) == 1
        click("editionPicker")
        click("editionChoice1")
        wait_for(lambda: archive.edition.get("loading") is False, "switch archived run")
        assert archive.edition["latest"]["path"] == before
        assert find("homeArticles").property("count") == 2
        click("editionPicker")
        click("editionChoice2")
        wait_for(lambda: archive.edition.get("loading") is False, "switch period")
        assert not find("homeCompare").isVisible(), "Different periods cannot be compared"
        click("editionPicker")
        click("editionChoice0")
        assert not archive.edition and find("homeArticles").property("count") == 3
        click("editionTrend")
        assert find("homePane").property("day") == "2026-11-25"
        click("clearDay")
        assert not find("homePane").property("day")
        click("homeStar0")
        click("nav6")
        assert find("libraryResults").property("count") == 1
        click("nav4")
        click("homeStar0")
        assert not archive.favorites
        click("openChecks")
        assert find("verificationList").isVisible()
        click("nav4")
        assert find("homeArticles").isVisible()
        print("PASS 报告期次 / 趋势筛选 / 收藏直达 / 核查队列")
        click("homeCompare")
        assert find("comparePane").isVisible()
        diff = archive.diff
        assert not diff["error"] and diff["sameScope"], diff
        assert (diff["before"], diff["after"]) == (before, after)
        assert {r["group"] for r in diff["rows"]} == {"verify", "common", "added"}
        missing, = [r for r in diff["rows"] if r["group"] == "verify"]
        assert missing["title"] == "园区建设计划"
        assert find("compareItems").property("count") == 1
        click("confirmDiff")
        assert archive.decisions == {missing["key"]: "done"}
        assert find("compareItems").property("count") == 0
        click("undoCompare")
        assert not archive.decisions and find("compareItems").property("count") == 1
        click("compareBack")
        assert find("homePane").isVisible()
        print("PASS 工作台 / 同周期对照 / 核对并撤销")

        click("nav2")
        assert find("documentLibrary").isVisible()
        results = find("libraryResults")
        assert results.property("count") == 5
        enter("libraryQuery", QUERY)
        assert results.property("count") == 1
        click("saveTopic")
        topic, = archive.topics
        assert topic["query"] == QUERY and find("saveTopic").property("text") == "移除专题"
        assert find("libraryExpand0").property("text").startswith("2 次收录")
        click("libraryExpand0")
        click("compareVersion0_1")
        assert find("documentLibrary").property("compareFirst")["path"] == before
        click("compareVersion0_0")
        dialog = find("textComparison")
        wait_for(lambda: dialog.property("opened") and not archive.textResult.get("loading"), "version diff")
        comparison = archive.textResult
        assert comparison.get("full"), comparison
        assert [r["title"] for r in comparison["items"]] == [TITLE, TITLE]
        assert [(r["left"], r["right"]) for r in comparison["rows"] if not r["same"]] == [
            (OLD_CLAUSE, NEW_CLAUSE)]
        QTest.keyClick(window, Qt.Key_Escape)
        wait_for(lambda: not dialog.property("visible"), "close version diff")
        print("PASS 资料库 / 多词查询 / 保存专题 / 同文件两版存档正文对比")

        click("libraryItem0")
        check_review()
        entry = find("reviewPane").property("entry")
        key, review_key = entry["key"], entry["reviewKey"]
        read_document("readStorage", INTRO + NEW_CLAUSE)
        print("PASS 指定记录回顾 / 读取存档正文")

        click("reviewStar")
        assert archive.favorites == {key: True}
        click("reviewDefer")
        assert archive.decisions == {review_key: "later"}
        assert find("reviewTitle").property("text") == "产业发展规划"
        click("reviewRow1")
        assert find("reviewPane").property("decision") == "later"
        click("reviewConfirm")
        assert archive.decisions == {review_key: "done"}
        assert find("reviewTitle").property("text") == "产业发展规划"
        click("reviewUndo")
        check_review()
        assert archive.decisions == {review_key: "later"}
        click("reviewNote")
        enter("noteText", NOTE)
        click("noteSave")
        wait_for(lambda: not find("noteEditor").property("visible"), "save note")
        assert archive.marks[key]["note"] == NOTE and not find("reviewPane").property("dirty")
        click("reviewBack")
        assert find("documentLibrary").isVisible() and find("libraryQuery").property("text") == QUERY
        assert find("libraryStar0").property("iconName") == "bookmark-check"
        assert archive.position(after)["key"] == key and not archive.position(before)
        click("nav4")
        assert find("homeReview").property("text") == "继续阅读"
        click("homeReview")
        check_review()
        assert find("reviewPane").property("decision") == "later"
        assert find("reviewStar").property("iconName") == "bookmark-check"
        click("reviewNote")
        assert find("noteText").property("text") == NOTE
        click("noteSave")
        saved = json.loads((root / "reading.json").read_text(encoding="utf-8"))
        assert saved["topics"] == [topic] and saved["marks"][key]["note"] == NOTE
        assert saved["marks"][key]["star"] and saved["marks"][review_key]["review"] == "later"
        print("PASS 收藏 / 暂缓 / 核对 / 撤销 / 批注落盘 / 返回并继续阅读")

        assert find("reviewPane").property("entry")["attachments"] == [ATTACHMENT]
        attachment_text = "申报表：项目名称、建设地点。"
        with patch("gov_report.attachment_reader.preview_attachment", return_value=dict(
                kind="PDF", pages=[dict(label="1", text=attachment_text)])) as preview:
            read_document("openAttachment0", attachment_text)
            preview.assert_called_once_with(ATTACHMENT["url"], ATTACHMENT["name"])
        click("reviewBack")
        assert find("homePane").isVisible()
        print("PASS 离线附件预览 / 返回工作台")
        click("nav2")
        find("libraryQuery").setProperty("text","储能 限报一个项目")
        assert results.property("count") == 0
        click("searchAllBodies")
        wait_for(lambda: results.property("count")==1, "match older archived body")
        assert archive.bodySearch["available"]==2 and archive.bodySearch["total"]==6
        click("libraryItem0")
        wait_for(lambda: find("documentViewer").property("opened"), "open body hit")
        assert find("reviewPane").property("report")["path"]==before
        assert find("documentText").property("selectedText")=="限报一个项目"
        click("closeDocument")
        click("reviewBack")
        assert not warnings, warnings
        print("PASS 跨期正文检索 / 仅命中旧版 / 选择原句")
    except Exception:
        traceback.print_exc()
        if warnings:
            print(warnings, file=sys.stderr)
        app.exit(1)
    else:
        app.exit(0)


def main():
    with TemporaryDirectory(prefix="workbench-") as folder, ExitStack() as stack:
        root = Path(folder)
        stack.enter_context(patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                                      QML_DISABLE_DISK_CACHE="1", GOV_REPORT_HOME=folder, HOME=folder))
        stack.enter_context(patch.object(ui, "APP_DIR", root))
        blocked = [stack.enter_context(patch(target, side_effect=AssertionError(target))) for target in
                   ("socket.getaddrinfo", "socket.socket.connect", "subprocess.Popen")]
        opened = stack.enter_context(patch.object(QDesktopServices, "openUrl", return_value=False))
        config = root / "config"
        config.mkdir()
        write_json(config / "sources.yaml", [dict(name=SITE, region="国家", base_url=BASE)])
        write_json(config / "crawl_scope.yaml", {})
        write_json(config / "map-regions.yaml", [dict(region="国家", title="测试地区", city="测试市",
                                                      lon=100, lat=30, lx=.5, ly=.5)])
        paths = make_reports(root)
        store = SettingsStore(root / "settings.json", root / "no-legacy-settings")
        store.save(dict(output_root=str(root / "output"), use_llm=False, browser_fallback=False,
                        intro_seen=True, reduced_motion=True))

        def factory():
            # launch_workspace has loaded the bundled fonts; keep all configuration local to the fixture.
            stack.enter_context(patch.object(ui, "ROOT", root))
            sources = ui.Sources()
            return sources, DesktopController(sources, store, root, enable_updates=False)

        result = ui.launch_workspace(factory, partial(run_checks, paths=paths), root)
        for guard in [*blocked, opened]:
            guard.assert_not_called()
        return result


if __name__ == "__main__":
    raise SystemExit(main())
