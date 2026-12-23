"""Read completed tasks locally. Manual decisions never write back to crawl state."""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import threading
import uuid
from contextlib import closing
from copy import copy
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Property, Signal, Slot

from .date_utils import resolve_date_range
from .evidence import document_facts, personnel_summary


TIERS = ("强行业相关", "泛政务参考", "人事任免")
PERIOD = re.compile(r"周报_(\d{4}-\d{2}-\d{2})_至_(\d{4}-\d{2}-\d{2})$")


def report_period(pdf):
    match = PERIOD.search(pdf.stem)
    return match.groups() if match else None


def read_json(path, default):
    if not path.is_file():
        return default
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, type(default)):
        raise ValueError("报告文件格式不正确")
    return data


def read_records(folder):
    records = read_json(folder / "data.json", [])
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("title"), str):
            raise ValueError("清单数据不完整，请打开原 PDF")
        for field in ("publish_date","source_name","region","summary","category","url","focus",
                      "document_number","official_document_type","related_directions"):
            if r.get(field) is not None and not isinstance(r[field],str):
                raise ValueError("清单字段格式异常，请打开原 PDF")
        if "attachments" in r:
            attachments = r["attachments"]
            if not isinstance(attachments, list) or any(not isinstance(a,dict) for a in attachments):
                r["attachments"] = []
        if r.get("focus") not in ("直接相关", "间接相关", "人事任免", "泛政务参考"):
            r.pop("focus", None)
    return records


def web_url(value):
    try:
        if not isinstance(value, str) or re.search(r"[\s\\]", value):
            return ""
        parts = urlsplit(value)
        if parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.password:
            return value
    except (ValueError, TypeError):
        pass
    return ""


def tier(record):
    from .pdf_report import is_general_policy
    if "人事任免" in str(record.get("category", "")):
        return TIERS[2]
    return TIERS[1] if is_general_policy(record) else TIERS[0]


def reading_text(text):
    """Reflow likely inline breaks for display only. Keep lists, tables and signatures."""
    lines = []
    prefix = re.compile(r"^(?:第[一二三四五六七八九十百零〇\d]+[条章节]|[一二三四五六七八九十\d]+[、.]|"
                        r"[（(][一二三四五六七八九十\d]+[）)]|附件|附表|联系|电话|邮[箱编]|来源[:：]|发布[日期时]|"
                        r"(?:19|20)\d\d年\d{1,2}月\d{1,2}日$)")
    for raw in text.splitlines():
        line = raw.strip()
        previous = lines[-1] if lines else ""
        if not line:
            if previous:
                lines.append("")
            continue
        if (previous and len(previous)<1500 and not previous.endswith(("。","！","？","；",";","!","?","：附件")) and
                not prefix.match(line) and not re.search(r"[|\t]", previous+line) and
                not re.search(r"[a-zA-Z]$",previous) and
                (re.match(r"^[，。、；）》：]",line) or previous[-1] in "《（、，：" or
                 re.search(r"[，、；《（]",previous) or
                 previous in ("按照","根据","经研究","经研究决定","其中","有关","现将","关于","联系") or
                 (len(line)<=3 and previous[-1].isdigit()))):
            lines[-1] += line
        else:
            lines.append(line)
    return "\n".join(lines).strip()


def incomplete_summary(row):
    summary = (row.get("summary") or "").strip()
    return not summary or bool(re.search(r"请先登录|更多功能请|^任职时间[^。]*[。；]*(?:关于.*通知\d*)?$", summary))


def problem_rows(coverage):
    for source in coverage.get("sources", []):
        name = source["name"]
        for issue in source.get("issues", []):
            group = {"historical_hint": "history", "llm_failed": "model", "unjudged":"unjudged"}.get(issue.get("status"))
            if not group:
                group = {"content_unparsed": "body", "date_conflict": "date", "date_unverified": "date",
                         "date_budget_exhausted": "date", "not_found": "missing"}.get(issue.get("failure_kind"), "other")
            yield dict(issue, group=group, source_name=name)
        for page in source.get("details", []):
            if page.get("status") in ("empty", "failed", "pending"):
                yield dict(page, group="column", title=page.get("column") or "栏目入口", source_name=name,
                           reason=page.get("reason") or page.get("outcome") or "未完成列表核查", url=page.get("url"))
        for row in source.get("boundary_date_checks", []):
            yield dict(row, source_name=name, group="boundary")


def add_saved_dates(coverage, folder, checkpoint):
    """Look up missing evidence for older reports, never create or modify a task DB."""
    if not checkpoint or not Path(checkpoint).is_file():
        return
    try:
        with closing(sqlite3.connect(Path(checkpoint).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            query = "SELECT payload FROM entries WHERE kind=? AND source=? AND key=?"
            task = db.execute(query, ("meta", "", "task")).fetchone()
            if not task or Path(json.loads(task[0])["output_dir"]).resolve() != folder.resolve():
                return
            for source in coverage.get("sources", []):
                for issue in source.get("issues", []):
                    if "detail_date" in issue or issue.get("status") != "detail_failed":
                        continue
                    row = db.execute(query, ("candidate", source["name"], issue["url"])).fetchone()
                    if row:
                        candidate = json.loads(row[0])
                        article = candidate.get("article") or {}
                        issue.update(list_date=(candidate["item"].get("publish_date") or "")[:10],
                                     detail_date=(article.get("publish_date") or "")[:10],
                                     detail_date_source=article.get("date_source", ""))
    except (sqlite3.Error, OSError, KeyError, ValueError, TypeError):
        return


def checkpoint_index(hint=None, runtime=None):
    """Index the app's own run folders once per scan, not once for every report."""
    paths = []
    if hint:
        paths.append(Path(hint))
    if runtime:
        paths.extend(Path(runtime).glob("*/task.sqlite3"))
    folders = {}
    for path in dict.fromkeys(paths):
        try:
            if not path.is_file():
                continue
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=0.3)) as db:
                row = db.execute("SELECT payload FROM entries WHERE kind='meta' AND source='' AND key='task'").fetchone()
                if row:
                    folders.setdefault(Path(json.loads(row[0])["output_dir"]).resolve(), path)
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
            continue
    return folders


def original_folder(folder):
    if folder.name.startswith("review-") and (folder / "review_log.json").is_file():
        return folder.parent
    return folder


def matching_checkpoint(folder, hint=None, runtime=None, *, index=None):
    # Never open arbitrary paths supplied by a report or its revision log.
    folder = folder.resolve()
    local = folder / "task.sqlite3"
    if local.is_file() and not local.is_symlink() and folder in checkpoint_index(local):
        return local
    if index is None:
        index = checkpoint_index(hint,runtime)
    return index.get(folder)


def saved_bodies(path, records):
    if not path:
        return {}
    result = {}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            unresolved = {}
            for r in records:
                url = web_url(r.get("url"))
                if not url:
                    continue
                variants = (url, url.replace("https://","http://",1), url.replace("http://","https://",1))
                rows = db.execute("SELECT payload FROM entries WHERE kind='candidate' AND source=? AND key IN (?,?,?)",
                                  (r.get("source_name",""), *variants))
                for (payload,) in rows:
                    data = json.loads(payload)
                    if data.get("status") != "included":
                        continue
                    stored = data.get("record") or {}
                    if stored.get("source_name") and r.get("source_name") != stored["source_name"]:
                        continue
                    if stored.get("url") and stored["url"] not in variants:
                        continue
                    if r.get("content_hash") and r["content_hash"] != stored.get("content_hash"):
                        continue
                    body = (data.get("article") or {}).get("text", "")
                    if isinstance(body,str) and body.strip():
                        result[url] = body
                        break
                if url not in result and r.get("content_hash"):
                    unresolved[r.get("source_name",""),url,r["content_hash"]] = url
            if unresolved:
                # A redirected article is keyed by its original request URL in
                # the checkpoint. Require agreement on the final URL AND hash.
                sources = sorted({k[0] for k in unresolved})
                params = ",".join("?" for _ in sources)
                rows = db.execute(
                    f"SELECT source, payload FROM entries WHERE kind='candidate' AND source IN ({params}) "
                    "AND json_extract(payload,'$.status')='included'", sources)
                for source, payload in rows:
                    data = json.loads(payload)
                    stored = data.get("record") or {}
                    key = source, stored.get("url"), stored.get("content_hash")
                    body = (data.get("article") or {}).get("text")
                    if key in unresolved and isinstance(body,str) and body.strip() and stored.get("source_name",source)==source:
                        result[unresolved.pop(key)] = body
                        if not unresolved:
                            break
    except (sqlite3.Error, OSError, TypeError, ValueError, KeyError, AttributeError):
        pass
    return result


def recover_body(issue):
    from .http import HttpClient
    from .classifier import make_summary
    from .parser import extract_article
    from .date_utils import fmt_date
    url = web_url(issue.get("url"))
    parts = urlsplit(url)
    if not parts.netloc.lower().endswith(".gov.cn") or issue.get("group") not in {"body","included","date","model","unjudged"}:
        raise ValueError("仅支持从政府网站重新读取原文")
    client = HttpClient(browser_fallback=False)
    try:
        html, final = client.fetch_text(url)
        target = urlsplit(final)
        if (target.netloc.lower(), target.path, target.query) != (parts.netloc.lower(), parts.path, parts.query):
            raise ValueError("原文地址发生跳转，请先人工核对")
        article = extract_article(html, final, issue["title"], issue["source_name"])
        if len(article.text) < 20 or article.text.strip() == article.title:
            raise ValueError("仍未取得完整正文，请打开原文核对")
        published = (fmt_date(article.publish_date) if article.date_source in
                     {"标题栏发布日期", "发布元数据", "发布日期"} else "")
        info = document_facts(article.title, article.text, "人事任免" in str(issue.get("category","")))
        return {**issue, **info, "title":article.title, "summary":make_summary(article.title,article.text,{}),
                "publish_date":published, "body":article.text[:12000]}
    finally:
        client.session.close()


class Report:
    def __init__(self, pdf, checkpoint=None, runtime=None):
        self.pdf = Path(pdf)
        folder = self.pdf.parent
        period = report_period(self.pdf)
        if not period or not self.pdf.is_file() or not (folder / "data.json").is_file():
            raise ValueError("未找到这期周报的配套数据，可直接打开 PDF")
        self.start, self.end = period
        self.original = read_records(folder)
        self.records = list(self.original)
        self.runtime = read_json(folder / "runtime_summary.json", {})
        self.coverage = self.runtime.get("coverage") or read_json(folder / "coverage_summary.json", {})
        self.revision = (folder / "review_log.json").is_file()
        self.bodies = {}
        original = original_folder(folder)
        path = matching_checkpoint(original, checkpoint, runtime)
        if path:
            add_saved_dates(self.coverage, original, path)
            self.bodies = saved_bodies(path,self.original)
        self._descriptions = {}
        self.issues = list(problem_rows(self.coverage))

    def _can_rebuild(self, row):
        return (not row.get("focus") and bool(self.bodies.get(row.get("url")))
                and not str(row.get("decision_source","")).startswith("人工"))

    def rebuilt(self):
        """Prepare a revision from this report's own snapshots. Never rerun collection."""
        if self.changes():
            raise ValueError("请先保存或撤销当前修改")
        from .archive import describe
        revision = copy(self)
        revision.records = list(self.original)
        for i, row in enumerate(self.original):
            if not self._can_rebuild(row):
                continue
            enriched = describe(row,self.bodies[row["url"]])
            focus = enriched["focus"]
            enriched["policy_tier"] = (TIERS[2] if focus == "人事任免" else
                                       TIERS[0] if focus == "直接相关" else TIERS[1])
            enriched["industry_relevance"] = "" if focus == "人事任免" else focus
            suggestion = personnel_summary(enriched.get("personnel_facts") or [])
            if suggestion and incomplete_summary(row):
                enriched["summary"] = suggestion
            revision.records[i] = enriched
        if not revision.changes():
            raise ValueError("没有可按存档正文更新的旧条目")
        return revision

    def validate_unique(self, replacement=None):
        from .archive import address
        seen = set()
        for i, row in enumerate(self.records):
            if replacement and replacement[0] == i:
                row = replacement[1]
            if row and (key := address(row.get("url"))):
                if key in seen:
                    raise ValueError("该网址已在清单中，请先移除重复条目")
                seen.add(key)

    def change(self, index, title, day, classification, summary, agency, url):
        title, agency, url = title.strip(), agency.strip(), url.strip()
        focus = "直接相关" if classification == TIERS[0] else classification
        if classification in ("直接相关","间接相关"):
            classification = TIERS[0] if classification == "直接相关" else TIERS[1]
        if not title or not agency or classification not in TIERS or not web_url(url):
            raise ValueError("请填写标题、发布机构和有效的网页地址")
        if any(value.startswith(("=", "+", "-", "@")) for value in (title, agency, summary.strip())):
            raise ValueError("请勿使用电子表格公式作为内容")
        try:
            day = date.fromisoformat(day).isoformat()
        except ValueError:
            raise ValueError("日期格式不正确") from None
        if not self.start <= day <= self.end:
            raise ValueError("发布日期必须在本期统计范围内")
        from .crawler import normalize_url_for_dedupe
        canonical = normalize_url_for_dedupe(url)
        if any(i != index and r and normalize_url_for_dedupe(r.get("url", "")) == canonical
               for i, r in enumerate(self.records)):
            raise ValueError("该网址已在清单中")
        if index == -1:
            if not summary.strip():
                raise ValueError("补录时请填写摘要")
            index = len(self.records)
            self.records.append(None)
        old = self.original[index] if index < len(self.original) else {}
        from .archive import describe
        old_focus = describe(old,self.bodies.get(url,""))["focus"] if old else ""
        if old and (title, day, classification, focus, summary.strip(), agency, url) == (
                old["title"], old.get("publish_date"), tier(old), old_focus, (old.get("summary") or "").strip(),
                old.get("source_name"), old.get("url")):
            self.records[index] = old
            return index
        record = dict(old, title=title, source_name=agency, url=url, publish_date=day, summary=summary.strip(),
                      policy_tier=classification, category="人事任免" if classification == TIERS[2] else "政策文件",
                      decision_source="人工审核" if old else "人工补录", rule_reason="按人工核对结果收录", llm_reason="")
        if old.get("publish_date") != day:
            record.update(date_source="人工确认", date_review_quote="", date_review_model="", date_uncertain=False)
        if old.get("category") != record["category"]:
            record.update(personnel_stage="", policy_subtype="")
            record.pop("personnel_facts",None)
        text_changed = title != old.get("title") or summary.strip() != old.get("summary")
        if text_changed or not old or classification != tier(old) or focus != old_focus:
            for key in ("document_number", "effective", "effective_quote", "deadline", "deadline_quote",
                        "personnel_facts", "focus", "focus_reason"):
                record.pop(key, None)
            record.update(document_facts(title, summary, classification == TIERS[2]))
        if not old or classification != tier(old) or focus != old_focus or record.get("focus") != focus:
            record["focus"] = focus
            record["focus_reason"] = "按人工确认的周报分类展示"
        record["industry_relevance"] = "" if classification == TIERS[2] else record.get("focus","")
        if text_changed:
            record.update(source_excerpt="",change_points="")
        self.records[index] = record
        return index

    def changes(self):
        result = []
        for i, after in enumerate(self.records):
            before = self.original[i] if i < len(self.original) else None
            if after != before:
                result.append({"before": before, "after": after})
        return result

    def view(self):
        from .archive import address, describe, edition_key, identity, issue_key
        rows = []
        known = {address(r["url"]):i for i, r in enumerate(self.records) if r and web_url(r.get("url"))}
        for i, record in enumerate(self.records):
            old = self.original[i] if i < len(self.original) else None
            r = record or old
            if r:
                url = web_url(r.get("url"))
                body = self.bodies.get(url, "")
                if r is old:
                    if i not in self._descriptions:
                        self._descriptions[i] = describe(r, body)
                    facts = self._descriptions[i]
                else:
                    facts = describe(r, body)
                suggested = personnel_summary(facts.get("personnel_facts", []))
                key = identity(address(url)) if url else identity(str(self.pdf),i)
                edition = edition_key(r)
                rows.append(dict(facts, uid=i, group=tier(r) if record else "removed", edition=edition,
                                 modified=record != old, url=url, key=key, reviewKey=identity(str(self.pdf), edition),
                                 hasBody=bool(body and record),attachments=(r.get("attachments") or []) if record else [],
                                 incompleteSummary=bool(suggested and incomplete_summary(r)),
                                 suggestion=suggested if suggested and suggested != r.get("summary") else ""))
        rows.extend(dict(r, uid=-i-2, url=web_url(r.get("url")), linked=known.get(address(r.get("url")), -1),
                         key=issue_key(self.pdf,r),reviewKey=issue_key(self.pdf,r))
                    for i, r in enumerate(self.issues))
        return dict(start=self.start, end=self.end, path=str(self.pdf), rows=rows,
                    total=sum(bool(r) for r in self.records), edits=len(self.changes()), revision=self.revision,
                    upgradable=sum(self._can_rebuild(row) for row in self.original),
                    siteCount=self.coverage.get("total", 0), elapsed=self.runtime.get("elapsed_text", ""),
                    llm=self.runtime.get("llm", {}))

    def export(self):
        from .report import export_all
        changes = self.changes()
        if not changes:
            raise ValueError("暂无需要保存的修改")
        self.validate_unique()
        records = sorted((r for r in self.records if r), key=lambda r: r["publish_date"], reverse=True)
        start, end = resolve_date_range(start_date=self.start, end_date=self.end)
        root = self.pdf.parent
        # A revision is published atomically and always remains next to its original task.
        if self.revision and root.name.startswith("review-"):
            root = root.parent
        dest = root / ("review-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
        with tempfile.TemporaryDirectory(dir=root, prefix=".review-") as temp:
            stage = Path(temp)
            paths = export_all(records, stage, start, end, {}, report_context={"coverage": self.coverage})
            pdf = Path(paths["pdf"])
            if not pdf.is_file():
                raise ValueError("未能生成修订版 PDF")
            log = {"original": str(self.pdf.relative_to(root)), "changes": changes}
            for filename, data in (("review_log.json", log), ("coverage_summary.json", self.coverage)):
                (stage / filename).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            stage.rename(dest)
        return dest / pdf.name


class ReviewSession(QObject):
    changed = Signal()
    busyChanged = Signal()
    opened = Signal()
    saved = Signal(str)
    error = Signal(str)
    recovered = Signal("QVariantMap")
    _done = Signal(object, str, str)
    attachmentReady = Signal(int, "QVariantMap")

    def __init__(self, parent):
        super().__init__(parent)
        self.report = None
        self._attachment_token = 0
        self._busy = False
        self._activity = ""
        self._done.connect(self._finish)

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property(str, notify=busyChanged)
    def activity(self):
        return self._activity if self._busy else ""

    @Property("QVariantMap", notify=changed)
    def data(self):
        return self.report.view() if self.report else {}

    def _run(self, fn, action):
        if self._busy:
            return
        self._busy = True
        self._activity = {"load":"正在读取周报", "save":"正在生成修订版", "recover":"正在提取正文"}[action]
        self.busyChanged.emit()

        def work():
            try:
                result = fn()
            except Exception as error:
                message = str(error) if type(error) is ValueError else "无法处理周报，请检查数据文件或目录权限"
                self._done.emit(None, message, action)
            else:
                self._done.emit(result, "", action)
        threading.Thread(target=work, daemon=True).start()

    @Slot(object, str, str)
    def _finish(self, result, error, action):
        self._busy = False
        self.busyChanged.emit()
        if error:
            self.error.emit(error)
            return
        if action == "recover":
            self.recovered.emit(result)
            return
        self.report = result
        self.changed.emit()
        if action == "save":
            self.saved.emit(str(result.pdf))
        else:
            self.opened.emit()

    @Slot(str)
    def load(self, path):
        checkpoint = getattr(self.parent(), "_task_path", "")
        store = getattr(self.parent(), "store", None)
        runtime = store.path.parent/"runtime" if store else None
        self._run(lambda: Report(path, checkpoint, runtime), "load")

    @Slot(int)
    def recover(self, uid):
        if not self.report or self._busy:
            return
        if 0 <= uid < len(self.report.records) and self.report.records[uid]:
            issue = dict(self.report.records[uid], uid=uid, group="included")
        elif 0 <= -uid-2 < len(self.report.issues):
            issue = dict(self.report.issues[-uid-2],uid=uid)
        else:
            return
        self._run(lambda: recover_body(issue), "recover")

    @Slot(int, result=str)
    def archivedBody(self, uid):
        if self.report and 0 <= uid < len(self.report.records):
            record = self.report.records[uid] or {}
            return self.report.bodies.get(record.get("url"), "")
        return ""

    @Slot(str, result=str)
    def readingText(self, text):
        return reading_text(text)

    @Slot(int, int, result=int)
    def previewAttachment(self, uid, index):
        """Fetch only a link attached to the selected record, never file paths from a report."""
        if not self.report or not 0 <= uid < len(self.report.records):
            return -1
        record = self.report.records[uid] or {}
        items = record.get("attachments")
        if not isinstance(items, list) or not 0 <= index < len(items) or not isinstance(items[index], dict):
            return -1
        link = items[index]
        url = web_url(link.get("url"))
        if not url:
            return -1
        self._attachment_token += 1
        token = self._attachment_token

        def work():
            try:
                from .attachment_reader import preview_attachment
                result = preview_attachment(url, str(link.get("name") or ""))
            except Exception as exc:
                result = {"error":str(exc) if isinstance(exc, ValueError) else "未能读取附件，请打开原文核对。"}
            try:
                self.attachmentReady.emit(token, result)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()
        return token

    @Slot()
    def save(self):
        self._export(False)

    @Slot()
    def rebuild(self):
        self._export(True)

    def _export(self, rebuild):
        report = self.report
        if not report or self._busy:
            return
        store = getattr(self.parent(), "store", None)
        runtime = store.path.parent/"runtime" if store else None
        checkpoint = getattr(self.parent(), "_task_path", "")
        def work():
            revision = report.rebuilt() if rebuild else report
            return Report(revision.export(), checkpoint, runtime)
        self._run(work, "save")

    @Slot(int, str, str, str, str, str, str, result=int)
    def edit(self, index, title, day, classification, summary, agency, url):
        if self._busy or not self.report or not -1 <= index < len(self.report.records):
            return -1
        try:
            uid = self.report.change(index, title, day, classification, summary, agency, url)
        except ValueError as error:
            self.error.emit(str(error))
            return -1
        self.changed.emit()
        return uid

    @Slot(int, bool)
    def remove(self, index, undo):
        if self._busy or not self.report or not 0 <= index < len(self.report.records):
            return
        replacement = self.report.original[index] if undo and index < len(self.report.original) else None
        if replacement:
            try:
                self.report.validate_unique((index,replacement))
            except ValueError as exc:
                self.error.emit(str(exc))
                return
        self.report.records[index] = replacement
        self.changed.emit()
