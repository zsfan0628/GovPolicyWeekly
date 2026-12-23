"""Durable, task-local crawl checkpoints. Never stores model credentials."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections import defaultdict
from contextlib import closing, contextmanager
from pathlib import Path


_ISSUE_STATUSES = ("llm_failed", "detail_failed", "historical_hint", "pending", "unjudged")
_PAGE_FIELDS = ("column", "status", "outcome", "links", "candidates", "reason", "stop", "failure_kind", "http_status")


def _summary_value(path):
    # Match dict.get(key, ""): an explicit JSON null is different from a missing key.
    return f"CASE WHEN json_type(payload, '$.{path}') IS NULL THEN '' ELSE json_extract(payload, '$.{path}') END"


# Use the same expressions for the partial index and the read. Only issues and
# boundary checks need more than a status; never index article/record bodies.
_CANDIDATE_COLUMNS = f"""
    source, json_extract(payload, '$.status'), json_extract(payload, '$.boundary_detail_check'),
    CASE WHEN json_extract(payload, '$.boundary_detail_check') OR json_extract(payload, '$.status') IN {_ISSUE_STATUSES}
    THEN json_object(
        'url', {_summary_value('item.url')}, 'title', {_summary_value('item.title')},
        'list_date', json_extract(payload, '$.item.publish_date'),
        'detail_date', json_extract(payload, '$.article.publish_date'),
        'detail_date_source', {_summary_value('article.date_source')},
        'reason', {_summary_value('reason')}, 'included_date', {_summary_value('record.publish_date')},
        'column', {_summary_value('column')}, 'failure_kind', {_summary_value('failure_kind')},
        'http_status', json_extract(payload, '$.http_status'))
    END"""


@contextmanager
def task_lock(path):
    if path is None:
        yield
        return
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        if lock_path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("该任务正在另一个进程运行，请等待完成后再恢复") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class TaskState:
    def __init__(self, path, metadata=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS entries "
                       "(kind TEXT, source TEXT, key TEXT, payload TEXT, PRIMARY KEY(kind, source, key))")
            self._summary_index = ""
            if sqlite3.sqlite_version_info >= (3, 40, 0):
                try:
                    db.execute(f"CREATE INDEX IF NOT EXISTS candidate_summary_v1 ON entries "
                               f"({_CANDIDATE_COLUMNS}) WHERE kind='candidate'")
                    self._summary_index = "INDEXED BY candidate_summary_v1"
                except sqlite3.OperationalError as exc:
                    # Older read-only task files can still use the projection without an index.
                    if "readonly" not in str(exc).lower():
                        raise
        if metadata is not None:
            previous = self.get("meta", "", "task")
            if previous and previous != metadata:
                raise ValueError("任务日期、站点或采集规则已改变，请新建任务；恢复任务只允许更改模型连接配置")
            self.put("meta", "", "task", metadata)

    def put(self, kind, source, key, payload):
        with self.lock, closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("INSERT OR REPLACE INTO entries VALUES (?, ?, ?, ?)",
                       (kind, source, key, json.dumps(payload, ensure_ascii=False)))

    def get(self, kind, source, key):
        with self.lock, closing(sqlite3.connect(self.path, timeout=30)) as db:
            row = db.execute("SELECT payload FROM entries WHERE kind=? AND source=? AND key=?",
                             (kind, source, key)).fetchone()
        return json.loads(row[0]) if row else None

    def rows(self, kind, source=None):
        query = "SELECT source, key, payload FROM entries WHERE kind=?"
        args = [kind]
        if source is not None:
            query += " AND source=?"
            args.append(source)
        with self.lock, closing(sqlite3.connect(self.path, timeout=30)) as db:
            rows = db.execute(query + " ORDER BY rowid", args).fetchall()
        return [(name, key, json.loads(payload)) for name, key, payload in rows]

    def records(self, source=None):
        return [p["record"] for _, _, p in self.rows("candidate", source) if p.get("status") == "included" and p.get("record")]

    def statuses(self):
        """Snapshot outcomes without loading article bodies or cached HTML."""
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            return {(kind, source, key): status for kind, source, key, status in db.execute(
                "SELECT kind,source,key,json_extract(payload,'$.status') FROM entries WHERE kind IN ('page','candidate')")}

    def _summary_snapshot(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            # sqlite3's default transaction mode does not start a transaction for SELECT.
            db.execute("BEGIN")
            meta = db.execute("SELECT payload FROM entries WHERE kind='meta' AND source='' AND key='task'").fetchone()
            states = db.execute("SELECT source, key, payload FROM entries WHERE kind='source' ORDER BY rowid").fetchall()
            pages = db.execute("SELECT source, key, payload FROM entries WHERE kind='page' ORDER BY rowid").fetchall()
            candidates = db.execute(f"SELECT {_CANDIDATE_COLUMNS} FROM entries {self._summary_index} "
                                    "WHERE kind='candidate' ORDER BY rowid").fetchall()
        return meta, states, pages, candidates

    def summary(self):
        task, states, page_rows, candidate_rows = self._summary_snapshot()
        meta = (json.loads(task[0]) if task else None) or {}
        names = [s["name"] for s in meta.get("sources", [])]
        names += [n for n, _, _ in states if n not in names]
        source_states = {n: json.loads(p) for n, key, p in states if key == "state"}
        pages_by_source = defaultdict(list)
        for name, url, payload in page_rows:
            page = json.loads(payload)
            pages_by_source[name].append(dict(url=url, **{k: page.get(k, "") for k in _PAGE_FIELDS}))
        candidates_by_source = defaultdict(list)
        for name, outcome, boundary, info in candidate_rows:
            candidates_by_source[name].append((outcome, boundary, info))
        sources = []
        totals = dict(included=0, excluded=0, out_of_range=0, historical_hint=0, llm_failed=0, detail_failed=0,
                      pending=0, skipped_attachment=0, unjudged=0)
        labels = {"complete": "完成", "partial": "部分失败", "failed": "采集失败", "pending": "未完成"}
        for name in names:
            pages = pages_by_source[name]
            counts = dict.fromkeys(totals, 0)
            checks, issues = [], []
            for outcome, boundary, info in candidates_by_source[name]:
                if outcome in counts:
                    counts[outcome] += 1
                if info is None:
                    continue
                fields = json.loads(info)
                common = dict(url=fields["url"], title=fields["title"], list_date=(fields["list_date"] or "")[:10],
                              detail_date=(fields["detail_date"] or "")[:10], detail_date_source=fields["detail_date_source"],
                              status=outcome, reason=fields["reason"])
                if boundary:
                    checks.append(dict(common, included_date=fields["included_date"]))
                if outcome in _ISSUE_STATUSES:
                    issues.append(dict(common, column=fields["column"], failure_kind=fields["failure_kind"],
                                       http_status=fields["http_status"]))
            for key in totals:
                totals[key] += counts[key]
            failed = sum(p.get("status") in {"failed", "empty", "pending"} for p in pages)
            completed = sum(p.get("status") == "complete" for p in pages)
            source = source_states.get(name) or {}
            if not source.get("finished"):
                status = "pending"
            elif failed or counts["llm_failed"] or counts["detail_failed"] or counts["historical_hint"] or counts["pending"] or source.get("error"):
                status = "failed" if pages and not completed and failed == len(pages) else "partial"
            else:
                status = "complete"
            sources.append(dict(name=name, status=status, label=labels[status], pages=len(pages),
                                failed_pages=failed, counts=counts, boundary_date_checks=checks,
                                issues=issues, details=pages))
        return dict(sources=sources, counts=totals, start_date=meta.get("start_date", ""), end_date=meta.get("end_date", ""),
                    complete=sum(s["status"] == "complete" for s in sources),
                    partial=sum(s["status"] == "partial" for s in sources),
                    failed=sum(s["status"] == "failed" for s in sources),
                    pending=sum(s["status"] == "pending" for s in sources), total=len(sources))
