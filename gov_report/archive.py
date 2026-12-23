"""Local report catalogue, same-period comparisons and user-owned reading state."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QObject, QIODevice, QSaveFile, Property, Signal, Slot

from .evidence import document_facts
from .review import (Report, checkpoint_index, matching_checkpoint, original_folder, problem_rows,
                     read_json, report_period, saved_bodies, web_url)


def issue_key(path, row):
    return identity(str(path), row["group"], web_url(row.get("url")), row.get("source_name"),
                    row.get("column", ""), row.get("title", ""), row.get("status"), row.get("reason"),
                    row.get("failure_kind"), row.get("http_status"))


def edition_key(row):
    """A URL identifies a bookmark, not a specific edition or review decision."""
    return identity(*(row.get(field) for field in (
        "url", "source_name", "title", "publish_date", "content_hash", "summary", "category", "policy_tier",
        "date_source", "decision_source")))


def address(url):
    from .crawler import normalize_url_for_dedupe
    return normalize_url_for_dedupe(web_url(url))


def identity(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


def topic_name(title):
    """Group exact, unambiguous document names, not similarly worded local policies."""
    quoted = re.findall("《([^《》]{5,150})》", title)
    if title.count("《") != title.count("》") or title.count("《") > 1:
        return ""
    if len(quoted) == 1 and re.search(r"答记者问|解读|读懂|印发|发布|公布|图解|^《", title):
        return re.sub(r"\s", "", quoted[0])
    if re.search(r"(?:办法|条例|方案|名录|细则|规范|规定|清单|指引)(?:（[^）]+）)?$", title):
        return re.sub(r"\s", "", title)
    return ""


def describe(row, body=""):
    title = row.get("title") or "未命名文件"
    if row.get("focus"):
        return row
    content = body or "\n".join(str(row.get(k) or "") for k in ("summary", "source_excerpt", "change_points"))
    facts = document_facts(title, content, "人事任免" in str(row.get("category")))
    if not body and facts["focus_reason"].startswith("原文涉及"):
        facts["focus_reason"] = facts["focus_reason"].replace("原文涉及", "存档摘要涉及", 1)
    return {**row, **facts, "focus_basis":"存档正文" if body else "标题与存档摘要"}


def catalogue(reports, *, runtime=None, checkpoint=None):
    """reports are in newest-file-first order; revisions remain independently accessible."""
    documents, periods, topics = {}, defaultdict(list), defaultdict(list)
    latest, latest_rows, runs, editions = {}, [], [], []
    index = None
    for report in reports:
        path = report["reportPath"]
        period = report_period(Path(path))
        if not period or not report.get("reviewable"):
            continue
        records = report.get("records", [])
        legacy = [r for r in records if not r.get("focus")]
        bodies = {}
        if legacy:
            if index is None:
                index = checkpoint_index(checkpoint,runtime)
            root = original_folder(Path(path).parent)
            bodies = saved_bodies(matching_checkpoint(root, index=index), legacy)
        info = dict(path=path, start=period[0], end=period[1], created=report["reportDate"],
                    revision=report["revision"], count=len(records), fingerprint=report.get("fingerprint",""))
        editions.append(info)
        if not info["revision"]:
            periods[period].append(info)
            runs.append(info)
        current = not latest or period[1] > latest["end"]
        if current:
            latest, latest_rows = info, []
        for uid, raw in enumerate(records):
            url = web_url(raw.get("url"))
            row = describe(raw, bodies.get(url, ""))
            key = identity(address(url)) if url else identity(path, uid)
            title = str(row.get("title") or "未命名文件")
            edition = edition_key(raw)
            entry = dict(key=key, edition=edition, reviewKey=identity(str(path),edition), uid=uid,
                         path=path, title=title, url=url, date=row.get("publish_date") or "",
                         agency=row.get("source_name") or "", region=row.get("region") or "", focus=row["focus"],
                         reason=row.get("focus_reason", ""), basis=row.get("focus_basis",""), number=row.get("document_number") or "",
                         summary=row.get("summary") or "", topic=topic_name(title),
                         directions=row.get("related_directions") or "", period=period[0]+" 至 "+period[1],
                         kind=row.get("official_document_type") or "", effective=row.get("effective", ""),
                         deadline=row.get("deadline", ""), attachmentCount=len(row.get("attachments") or []))
            if current:
                latest_rows.append(entry)
            if key not in documents:
                documents[key] = dict(entry, versions=[], terms="")
                if entry["topic"]:
                    topics[entry["topic"]].append(key)
            doc = documents[key]
            # Keep filters and excerpts tied to the same edition. For instance, a
            # correction may remove matching text or move the original article date.
            doc["versions"].append(dict(info, **entry))
            doc["terms"] += " " + " ".join(str(entry[field]) for field in
                                           ("title", "agency", "summary", "number", "directions", "date", "region", "kind"))

    for doc in documents.values():
        doc["terms"] = doc["terms"].lower()
        # Keep the in-memory Qt model linear even for a frequently reposted notice.
        siblings = topics.get(doc["topic"], [])
        doc["relatedCount"] = max(0, len(siblings)-1)
        doc["related"] = [dict(key=k, title=documents[k]["title"], path=documents[k]["path"],
                               uid=documents[k]["uid"], agency=documents[k]["agency"])
                          for k in siblings[:7] if k != doc["key"]][:6]
    pairs = []
    for period in sorted(periods, key=lambda x: x[1], reverse=True):
        items = periods[period]
        for i in range(len(items)-1):
            pairs.append(dict(before=items[i+1], after=items[i]))
    docs = sorted(documents.values(), key=lambda r: r["date"], reverse=True)
    editions.sort(key=lambda info: info["end"], reverse=True)
    result = dict(documents=docs, latest=latest, recent=latest_rows, pairs=pairs, issues=[], sites=0,
                  editions=editions, runs=runs, siteRows=[],
                  regions=sorted({v["region"] for d in docs for v in d["versions"] if v["region"]}),
                  agencies=sorted({v["agency"] for d in docs for v in d["versions"] if v["agency"]}))
    if latest:
        _load_coverage(result)
    return result


def _load_coverage(result):
    path = result["latest"]["path"]
    try:
        folder = Path(path).parent
        coverage = read_json(folder / "runtime_summary.json", {}).get("coverage") or read_json(
            folder / "coverage_summary.json", {})
        result["sites"] = coverage.get("total", 0)
        if "siteRows" in result:
            result["siteRows"] = [_site_row(s) for s in coverage.get("sources",[])]
        result["issues"] = [dict(r, uid=-i-2, key=issue_key(path, r))
                            for i, r in enumerate(problem_rows(coverage))]
        result["unavailable"] = not coverage
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        result["unavailable"] = True


def _edition_rows(info, documents):
    # Versions contain the scanned entry plus report metadata, grouped by URL rather than file order.
    metadata = info.keys() - {"path"}
    rows = [{k: v for k, v in version.items() if k not in metadata}
            for doc in documents for version in doc["versions"] if version["path"] == info["path"]]
    rows.sort(key=lambda row: row["uid"])
    return rows


def _site_row(source):
    return {k: source.get(k) for k in ("name","status","pages","failed_pages","counts")}


@lru_cache(maxsize=256)
def _history_rows(path, fingerprint):
    # Cache just the site totals, never all the URLs from hundreds of reports.
    folder = Path(path).parent
    data = read_json(folder / "runtime_summary.json", {}).get("coverage") or read_json(
        folder / "coverage_summary.json", {})
    if not isinstance(data.get("sources"),list):
        raise ValueError("没有这次任务的站点覆盖记录")
    return {s["name"]: _site_row(s) for s in data.get("sources", [])}


def site_history(name, runs):
    history = []
    skipped = 0
    for run in runs:
        try:
            row = _history_rows(run["path"], run["fingerprint"]).get(name)
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            skipped += 1
            continue
        if row:
            history.append(dict(run, **row))
    return {"rows":history,"skipped":skipped,"name":name}


def _missing_evidence(report, wanted, *, allow_unattributed=False):
    if not wanted:
        return {}
    names = {key.partition("?")[0].rsplit("/", 1)[-1] for key in wanted}
    missing = {}
    sources = {s["name"] for s in report.coverage.get("sources", [])}

    def matches_source(key, row):
        if key not in wanted:
            return False
        source = row.get("source_name")
        if source:
            return source == wanted[key]
        return allow_unattributed or sources == {wanted[key]}

    for i, issue in enumerate(report.issues):
        key = address(issue.get("url"))
        if matches_source(key, issue) and issue["group"] not in {"column", "boundary"}:
            missing[key] = dict(issue, uid=-i-2)
    try:
        rejected = read_json(report.pdf.parent / "rejected_candidates.json", [])
    except (ValueError, OSError):
        rejected = []
    for r in rejected:
        if not isinstance(r, dict) or not isinstance(r.get("url"),str):
            continue
        basename = (r.get("url") or "").partition("?")[0].partition("#")[0].rstrip("/").rsplit("/",1)[-1]
        if basename not in names and not basename.lower().startswith(("index.", "default.")):
            continue
        key = address(r.get("url"))
        if matches_source(key, r) and key not in missing:
            missing[key] = r
        elif (matches_source(key,r) and "uid" not in missing[key] and
              r.get("status") != missing[key].get("status")):
            missing[key] = dict(status="conflict", reason="同一来源有不同判定结果，需核对原文。")
    return missing


def compare_reports(before, after):
    a,b = Report(before), Report(after)
    if (a.start, a.end) != (b.start, b.end) or a.pdf == b.pdf:
        raise ValueError("请选择同一统计期的两个不同任务")
    def entries(report):
        return {address(r["url"]): (i,r) for i,r in enumerate(report.records) if web_url(r.get("url"))}
    left,right = entries(a), entries(b)
    if len(left) != len(a.records) or len(right) != len(b.records):
        raise ValueError("存在无效或重复的原文地址，无法可靠对照")
    lost = _missing_evidence(b, {k:left[k][1].get("source_name") for k in left.keys()-right.keys()})
    gained = _missing_evidence(a, {k:right[k][1].get("source_name") for k in right.keys()-left.keys()},
                               allow_unattributed=True)
    sites = {s["name"]:s for s in b.coverage.get("sources", [])}
    keys = list(left) + [k for k in right if k not in left]
    rows = []
    for key in keys:
        uid_a,old = left.get(key, (-1, {}))
        uid_b,new = right.get(key, (-1, {}))
        r = new or old
        source = r.get("source_name", "")
        site = sites.get(source, {})
        issue = lost.get(key) or gained.get(key) or {}
        status = issue.get("status")
        reason = issue.get("reason") or ""
        if old and new:
            group = "common"
            label = "两次均收录"
            if old.get("summary") != new.get("summary"):
                label = "摘要有变化"
            reason = "两个任务均收录此网址。摘要或解析结果不同不等于政策内容修订。"
        elif new:
            group,label = "added","新增收录"
            prefix = "先前同址记录（未记录来源）：" if reason and not issue.get("source_name") else "先前任务："
            reason = prefix + (reason or "未找到对应的已收录记录")
        elif status == "excluded" and reason and not re.search("模糊候选默认不收录|未完成复判|LLM未启用", reason):
            group,label = "excluded","模型排除" if re.search("模型复判排除|GPT复判排除",reason) else "规则排除"
        else:
            group = "verify"
            if issue.get("failure_kind") == "content_unparsed":
                label = "正文缺失"
                reason = (reason.rstrip("。；") or "未提取到有效正文") + "。本次已发现网址，但缺少正文，不能据此判断内容不相关。"
            elif status == "out_of_range":
                label = "日期在期外"
            elif status in {"llm_failed","unjudged","excluded"}:
                label = "未完成复判"
            elif status:
                label = "仍待核查"
            elif site.get("status") == "failed":
                label = "站点受阻"
                reason = f"本次未发现该候选。对应站点 {site.get('failed_pages',0)} 个列表页未完成，不能认定官网没有更新。"
            elif source not in sites:
                label, reason = "范围待核", "本次没有这个站点的覆盖记录，请确认选择的站点是否相同。"
            else:
                label, reason = "未见候选", "本次没有该地址的判定记录，请核对入口、分页或链接变化。"
        decision = identity(str(a.pdf),str(b.pdf),key,edition_key(old),edition_key(new),group,label,
                            status,reason,issue.get("detail_date"),issue.get("list_date"),issue.get("failure_kind"))
        rows.append(dict(key=decision,group=group,label=label,reason=reason,
                         source=source,title=r.get("title", ""), url=r["url"], date=r.get("publish_date",""),
                         oldDate=old.get("publish_date",""),newDate=new.get("publish_date",""),
                         oldSummary=old.get("summary",""),newSummary=new.get("summary",""),
                         oldTitle=old.get("title",""),oldSource=old.get("source_name",""),
                         issueGroup=issue.get("group",""),
                         oldId=uid_a,newId=uid_b,issueId=issue.get("uid",-1) if old and not new else -1))
    return dict(rows=rows, before=str(a.pdf), after=str(b.pdf),
                sameScope=set(sites)=={s["name"] for s in a.coverage.get("sources", [])} and bool(sites))


def text_comparison(left, right, runtime, editions=("", "")):
    items, texts = [], []
    for (path, uid), expected in zip((left,right), editions):
        report = Report(path,runtime=runtime)
        if expected:
            matches = [i for i,r in enumerate(report.records) if edition_key(r)==expected]
            if len(matches)!=1:
                raise ValueError("所选版本已变化，请刷新政策库并重新选择文件。")
            uid = matches[0]
        if not 0 <= uid < len(report.records):
            raise ValueError("文件不在这份周报中")
        row = report.records[uid]
        items.append(dict(title=row["title"], url=web_url(row.get("url")), date=row.get("publish_date",""),
                          summary=row.get("summary") or "", agency=row.get("source_name","")))
        texts.append(report.bodies.get(row.get("url"), ""))
    full = all(t.strip() for t in texts)
    if not full:
        texts = [r["summary"] for r in items]
    if not all(t.strip() for t in texts):
        raise ValueError("没有可供对比的两份文本")
    pieces = [[s.strip() for s in re.split(r"(?<=[。；！？])|\n+", text) if s.strip()] for text in texts]
    rows = []
    for kind, i,j,k,l in SequenceMatcher(None,*pieces).get_opcodes():
        for n in range(max(j-i,l-k)):
            rows.append(dict(same=kind=="equal", left=pieces[0][i+n] if i+n<j else "",
                             right=pieces[1][k+n] if k+n<l else ""))
    return dict(rows=rows, items=items, full=full)


class Archive(QObject):
    """Immutable report index and separate, minimal reading preferences."""
    changed = Signal()
    editionChanged = Signal()
    _editionReady = Signal(int, object)
    compared = Signal()
    marksChanged = Signal()
    decisionsChanged = Signal()
    favoritesChanged = Signal()
    topicsChanged = Signal()
    positionsChanged = Signal()
    _loaded = Signal(int, object, str)
    textChanged = Signal()
    _textReady = Signal(int, object)
    historyReady = Signal(int, "QVariantMap")
    bodySearchChanged = Signal()
    _bodyReady = Signal(int, object)

    def __init__(self, owner):
        super().__init__(owner)
        self.path = None
        self.state = {}
        self.snapshot = catalogue([])
        self.lookup = {}
        self._edition = {}
        self._edition_token = 0
        self._editionReady.connect(self._show_edition)
        self.comparison = dict(index=-1, loading=False, rows=[])
        self._token = 0
        self._loaded.connect(self._apply)
        self._text = {}
        self._text_token = 0
        self._history_token = 0
        self._textReady.connect(self._show_text)
        self._body_token = 0
        self._body_search = {}
        self._bodyReady.connect(self._show_body_hits)

    def configure(self, folder):
        from PySide6.QtCore import QCoreApplication, QTimer

        path = Path(folder)/"reading.json"
        if self.path != path:
            self.chooseEdition("")
        self.path = path
        self._pending = []
        if not hasattr(self, "_retry"):
            self._retry = QTimer(self)
            self._retry.setSingleShot(True)
            self._retry.timeout.connect(self._store)
            app = QCoreApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self._store)
        self._retry.stop()
        self.state = {}
        try:
            self.state, _ = self._read_state()
        except OSError:
            self._state_notice("无法读取阅读状态，请检查本地目录权限")

    def _state_notice(self, message):
        toast = getattr(self.parent(), "toast", None)
        if toast is not None:
            toast.emit(message)

    def _read_state(self):
        from copy import deepcopy

        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            raw = b"{}"
        try:
            state = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(state, dict):
                raise ValueError
        except (ValueError, RecursionError):
            # A damaged file may still contain recoverable notes. Back it up
            # under the write lock before replacing it with the last good view.
            return deepcopy(self.state), raw
        damaged = False
        for field in ("marks", "positions"):
            values = state.get(field, {})
            state[field] = {k: v for k, v in values.items() if isinstance(v, dict)} if isinstance(values, dict) else {}
            damaged |= state[field] != values
        topics = state.get("topics", [])
        state["topics"] = [t for t in topics if isinstance(t, dict) and t.get("label")] if isinstance(topics, list) else []
        return state, raw if damaged or topics != state["topics"] else None

    @staticmethod
    def _write_state(path, data):
        output = QSaveFile(str(path))
        if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
            raise OSError(output.errorString())

    def _store(self, update=None):
        from copy import deepcopy
        from PySide6.QtCore import QCoreApplication, QLockFile

        if update is None and not getattr(self, "_pending", None):
            return
        notice = ""
        merged = None
        if self.path:
            self._retry.stop()
            if update:
                self._pending.append(update)
            lock = QLockFile(str(self.path) + ".lock")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if lock.tryLock(20):
                    merged, damaged = self._read_state()
                    for apply in self._pending:
                        apply(merged)
                    if damaged is not None:
                        backup = self.path.with_name("reading.corrupt-" + hashlib.sha256(damaged).hexdigest()[:16] + ".json")
                        self._write_state(backup, damaged)
                        notice = "阅读状态有损坏，已保留原始备份：" + backup.name
                    self._write_state(self.path, json.dumps(merged, ensure_ascii=False).encode("utf-8"))
                    self._pending.clear()
                elif lock.error() == QLockFile.LockError.LockFailedError and update and QCoreApplication.instance():
                    self._retry.start(150)
                else:
                    notice = "阅读状态未保存，请检查目录权限或稍后重试"
            except (OSError, ValueError, TypeError, RecursionError):
                notice = "阅读状态未保存，请检查本地文件和目录权限"
            finally:
                if lock.isLocked():
                    lock.unlock()

        # Preview mode has no storage. While locked, also keep the local edit
        # visible; only its field-level operation is replayed on the next write.
        if merged is None:
            merged = deepcopy(self.state)
            if update:
                update(merged)
        old, decisions, favorites = self.state, self.decisions, self.favorites
        self.state = merged
        if old.get("marks", {}) != self.marks:
            self.marksChanged.emit()
            if decisions != self.decisions:
                self.decisionsChanged.emit()
            if favorites != self.favorites:
                self.favoritesChanged.emit()
        if old.get("topics", []) != self.topics:
            self.topicsChanged.emit()
        if old.get("positions", {}) != merged.get("positions", {}):
            self.positionsChanged.emit()
        if notice:
            self._state_notice(notice)

    def replace(self, snapshot):
        if self.snapshot == snapshot:
            return
        old_index = self.comparison.get("index", -1)
        old_pairs = self.snapshot["pairs"]
        previous = old_pairs[old_index] if 0 <= old_index < len(old_pairs) else None
        self._body_token += 1
        self._body_search = {}
        self.bodySearchChanged.emit()
        self.snapshot = snapshot
        self.lookup = {row["key"]:row for row in snapshot["documents"]}
        self.chooseEdition(self._edition.get("latest", {}).get("path", ""))
        self.changed.emit()
        self.positionsChanged.emit()
        pairs = snapshot["pairs"]
        if previous and old_index < len(pairs) and pairs[old_index] == previous and not self.comparison.get("error"):
            return
        after = previous["after"]["path"] if previous else None
        index = next((i for i,pair in enumerate(pairs) if pair["after"]["path"] == after),0)
        self.compare(index)

    @Property("QVariantMap", notify=changed)
    def content(self):
        return self.snapshot

    @Property("QVariantMap", notify=editionChanged)
    def edition(self):
        return self._edition

    @Slot(str)
    def chooseEdition(self, path):
        info = None
        if path and path != self.snapshot["latest"].get("path"):
            info = next((item for item in self.snapshot["editions"] if item["path"] == path), None)
        self._edition_token += 1
        token = self._edition_token
        if not info:
            if self._edition:
                self._edition = {}
                self.editionChanged.emit()
            return

        documents = self.snapshot["documents"]
        pending = dict(latest=info, recent=[], sites=0, issues=[], unavailable=False, loading=True)
        self._edition = pending
        self.editionChanged.emit()

        def work():
            if token != self._edition_token:
                return
            result = dict(pending, recent=_edition_rows(info, documents), loading=False)
            if token != self._edition_token:
                return
            _load_coverage(result)
            try:
                self._editionReady.emit(token, result)
            except RuntimeError:
                pass  # Window closed while loading the selected edition.
        threading.Thread(target=work, daemon=True).start()

    @Slot(int, object)
    def _show_edition(self, token, result):
        if token == self._edition_token:
            self._edition = result
            self.editionChanged.emit()

    @Property("QVariantMap", notify=compared)
    def diff(self):
        return self.comparison

    @Property("QVariantMap", notify=marksChanged)
    def marks(self):
        return self.state.get("marks", {})

    @Property("QVariantMap", notify=decisionsChanged)
    def decisions(self):
        return {key:m["review"] for key,m in self.marks.items() if m.get("review")}

    @Property("QVariantMap", notify=favoritesChanged)
    def favorites(self):
        return {key:True for key,m in self.marks.items() if m.get("star")}

    @Property("QVariantList", notify=topicsChanged)
    def topics(self):
        return self.state.get("topics", [])

    @Slot(str, str, str)
    def mark(self,key,field,value):
        if not key or field not in ("star","review","read","note"):
            return
        def apply(state):
            marks = state.setdefault("marks", {})
            if value:
                marks.setdefault(key, {})[field] = value[:4000]
            elif key in marks:
                marks[key].pop(field, None)
                if not marks[key]:
                    del marks[key]
        self._store(apply)

    @Slot("QVariantMap")
    def toggleTopic(self, topic):
        # Two stale windows both clicking "save" should not cancel each other.
        topic = dict(topic)
        remove = topic in self.topics
        def apply(state):
            topics = state.setdefault("topics", [])
            if remove and topic in topics:
                topics.remove(topic)
            elif not remove and topic not in topics:
                topics.insert(0, topic)
        self._store(apply)

    @Slot(str, "QVariantMap")
    def remember(self, path, state):
        if not path or not state.get("key"):
            return
        position = dict(state)
        def apply(data):
            data.setdefault("positions", {})[identity(path)] = position
        self._store(apply)

    @Property(str, notify=positionsChanged)
    def lastReading(self):
        return self.position(self.snapshot.get("latest",{}).get("path","")).get("key","")

    @Slot(str, result="QVariantMap")
    def position(self, path):
        return self.state.get("positions",{}).get(identity(path),{})

    @Slot(str, result="QVariantMap")
    def document(self, key):
        return self.lookup.get(key,{})

    @Property("QVariantMap", notify=bodySearchChanged)
    def bodySearch(self):
        return self._body_search

    @Slot(str)
    def searchBodies(self, query):
        self._body_token += 1
        token = self._body_token
        query = query.strip()
        self._body_search = {"query":query, "loading":True} if query else {}
        self.bodySearchChanged.emit()
        if not query:
            return
        documents = self.snapshot["documents"]
        runtime = self.path.parent/"runtime" if self.path else None
        checkpoint = getattr(self.parent(), "_task_path", None)
        def work():
            from .body_search import search_bodies
            try:
                result = search_bodies(documents, query, runtime=runtime, checkpoint=checkpoint,
                                       cancelled=lambda: token != self._body_token)
            except Exception:
                result = {"error":"正文索引不可用，当前仅显示清单匹配"}
            if token != self._body_token:
                return
            try:
                self._bodyReady.emit(token, dict(result,query=query,loading=False))
            except RuntimeError:
                pass
        threading.Thread(target=work,daemon=True).start()

    @Slot(int, object)
    def _show_body_hits(self, token, result):
        if token == self._body_token:
            self._body_search = result
            self.bodySearchChanged.emit()

    @Slot(str, result=int)
    def siteHistory(self, name):
        self._history_token += 1
        token = self._history_token
        runs = self.snapshot["runs"]
        def work():
            result = site_history(name, runs)
            try:
                self.historyReady.emit(token,result)
            except RuntimeError:
                pass
        threading.Thread(target=work,daemon=True).start()
        return token

    @Slot(int)
    def compare(self, index):
        self._token += 1
        token = self._token
        pairs = self.snapshot["pairs"]
        pair = pairs[index] if 0 <= index < len(pairs) else None
        self.comparison = dict(index=index if pair else -1, loading=bool(pair), rows=[])
        self.compared.emit()
        if not pair:
            return
        def work():
            try:
                result = compare_reports(pair["before"]["path"], pair["after"]["path"])
                error = ""
            except Exception as exc:
                result = {}
                error = str(exc) if type(exc) is ValueError else "任务数据不完整，无法进行可靠对照"
            try:
                self._loaded.emit(token,result,error)
            except RuntimeError:
                pass  # Window closed while reading a large historical report.
        threading.Thread(target=work,daemon=True).start()

    @Property("QVariantMap", notify=textChanged)
    def textResult(self):
        return self._text

    @Slot(str,int,str,int)
    @Slot(str,int,str,int,str,str)
    def compareTexts(self, p1, i1, p2, i2, e1="", e2=""):
        self._text_token += 1
        token = self._text_token
        self._text = {"loading": True}
        self.textChanged.emit()
        runtime = self.path.parent/"runtime" if self.path else None
        def work():
            try:
                result = text_comparison((p1,i1),(p2,i2),runtime,(e1,e2))
            except ValueError as exc:
                result = {"error":str(exc) if type(exc) is ValueError else "所选版本数据不完整。"}
            except Exception:
                result = {"error":"未能取得两份可比的文本，请检查来源文件。"}
            try:
                self._textReady.emit(token,result)
            except RuntimeError:
                pass
        threading.Thread(target=work,daemon=True).start()

    @Slot(int,object)
    def _show_text(self,token,result):
        if token == self._text_token:
            self._text = result
            self.textChanged.emit()

    @Slot(int, object, str)
    def _apply(self, token, result, error):
        if token == self._token:
            self.comparison.update(result,loading=False,error=error)
            self.compared.emit()
