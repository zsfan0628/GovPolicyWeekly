import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from gov_report.task_state import TaskState


class SummaryScalingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "task.sqlite3"

    def test_large_task_reads_one_small_snapshot(self):
        names = [f"site-{i}" for i in range(30)]
        task = TaskState(self.path, {"sources": [{"name": n} for n in names]})
        body = "large article text" * 4096
        for name in reversed(names):
            task.put("source", name, "state", {"finished": True})
            task.put("page", name, "list", {"status": "complete", "stop": "end"})
            task.put("page_html", name, "list", {"html": body})
            for status in ("included", "excluded", "unjudged"):
                task.put("candidate", name, status, dict(
                    status=status, item=dict(url=name, title=status), article=dict(text=body),
                    boundary_detail_check=status == "included", record=dict(text=body)))

        connect = sqlite3.connect
        queries = []

        def limited_connection(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(queries.append)
            # Fail even an internal SQLite read of a full candidate on versions
            # that can serve expressions from an index, without timing the test.
            if hasattr(db, "setlimit") and sqlite3.sqlite_version_info >= (3, 40, 0):
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
            return db

        with patch("gov_report.task_state.sqlite3.connect", side_effect=limited_connection) as opened:
            result = task.summary()
        self.assertEqual(opened.call_count, 1)
        self.assertLessEqual(sum(q.lstrip().upper().startswith("SELECT") for q in queries), 4)
        self.assertEqual([s["name"] for s in result["sources"]], names)
        self.assertEqual((result["total"], result["complete"]), (30, 30))
        for key in ("included", "excluded", "unjudged"):
            self.assertEqual(result["counts"][key], 30)
        for source in result["sources"]:
            self.assertEqual(source["details"][0]["stop"], "end")
            self.assertEqual(source["issues"][0]["status"], "unjudged")
            self.assertEqual(source["boundary_date_checks"][0]["status"], "included")
        self.assertNotIn("large article text", json.dumps(result))
        self.assertEqual(task.records(names[0]), [dict(text=body)])

    def test_status_precedence_with_one_outcome_at_a_time(self):
        task = TaskState(self.path)
        task.put("source", "site", "state", {"finished": True})
        for outcome in ("historical_hint", "pending", "llm_failed", "detail_failed", "unjudged"):
            with self.subTest(outcome=outcome):
                task.put("candidate", "site", "same-key", {"status": outcome})
                site = task.summary()["sources"][0]
                self.assertEqual(site["status"], "complete" if outcome == "unjudged" else "partial")
                self.assertEqual(site["counts"][outcome], 1)
                self.assertEqual([i["status"] for i in site["issues"]], [outcome])
        task.put("source", "site", "state", {"finished": True, "error": "interrupted"})
        self.assertEqual(task.summary()["partial"], 1)
        task.put("source", "site", "state", {"finished": True})
        task.put("page", "site", "a", {"status": "failed"})
        self.assertEqual(task.summary()["failed"], 1)
        task.put("page", "site", "b", {"status": "complete"})
        self.assertEqual(task.summary()["partial"], 1)
        task.put("source", "site", "state", {"finished": False})
        self.assertEqual(task.summary()["pending"], 1)

    def test_legacy_rows_preserve_fields_status_and_row_order(self):
        meta = dict(sources=[dict(name=n) for n in ("partial", "new", "failed")],
                    start_date="2026-10-01", end_date="2026-10-07")
        item = dict(url="url", title="title", publish_date="2026-09-30T10:20:00")
        article = dict(publish_date="2026-10-02T12:00:00", date_source="header")
        page = dict(status="failed", column="news", outcome="no page", links=0, candidates=0,
                    reason="missing", stop="end", failure_kind="not_found", http_status=404)
        rows = [
            ("meta", "", "task", meta),
            ("source", "legacy", "state", dict(finished=True)),
            ("source", "failed", "state", dict(finished=True)),
            ("source", "partial", "state", dict(finished=True)),
            ("page", "failed", "z", page),
            ("page", "failed", "a", dict(status="empty")),
            ("page", "failed", "b", dict(status="pending", http_status=None)),
            ("candidate", "partial", "z", dict(status="historical_hint", item={"url": "old"})),
            ("candidate", "partial", "y", dict(status="detail_failed", item=item, article=article,
                                               column="policy", reason="busy", failure_kind="http", http_status=503,
                                               boundary_detail_check=True)),
            ("candidate", "partial", "a", dict(status="included", item=item, article=article,
                                               boundary_detail_check=True, record=dict(publish_date="2026-10-03"))),
            ("candidate", "partial", "b", dict(status="llm_failed")),
            ("candidate", "partial", "c", dict(status="pending")),
            ("candidate", "legacy", "d", dict(status="out_of_range")),
            ("candidate", "legacy", "e", dict(status="skipped_attachment")),
            ("candidate", "legacy", "f", dict(status="unknown")),
            ("candidate", "orphan", "g", dict(status="excluded")),
        ]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE entries (kind TEXT, source TEXT, key TEXT, payload TEXT, PRIMARY KEY(kind,source,key))")
            db.executemany("INSERT INTO entries VALUES (?,?,?,?)",
                           [(k, n, key, json.dumps(p)) for k, n, key, p in rows])

        connect = sqlite3.connect
        with patch("gov_report.task_state.sqlite3.connect",
                   side_effect=lambda *a, **kw: connect(self.path.as_uri() + "?mode=ro", uri=True)):
            read_only = TaskState(self.path).summary()
        task = TaskState(self.path)
        result = task.summary()
        self.assertEqual(result, read_only)
        self.assertEqual((result["start_date"], result["end_date"]), (meta["start_date"], meta["end_date"]))
        self.assertEqual([result[k] for k in ("total", "partial", "pending", "failed", "complete")], [4, 1, 1, 1, 1])
        self.assertEqual([(s["name"], s["status"]) for s in result["sources"]],
                         [("partial", "partial"), ("new", "pending"), ("failed", "failed"), ("legacy", "complete")])
        self.assertEqual(result["counts"], dict(included=1, excluded=0, out_of_range=1, historical_hint=1,
                                                llm_failed=1, detail_failed=1, pending=1, skipped_attachment=1, unjudged=0))
        partial, _, failed, _ = result["sources"]
        self.assertEqual(failed["pages"], failed["failed_pages"])
        self.assertEqual([p["url"] for p in failed["details"]], ["z", "a", "b"])
        self.assertEqual(failed["details"][0], dict(url="z", **page))
        self.assertEqual([p["http_status"] for p in failed["details"]], [404, "", None])
        self.assertEqual([p["status"] for p in partial["issues"]],
                         ["historical_hint", "detail_failed", "llm_failed", "pending"])
        self.assertEqual(partial["issues"][0], dict(url="old", title="", list_date="", detail_date="",
                                                    detail_date_source="", status="historical_hint", reason="",
                                                    column="", failure_kind="", http_status=None))
        common = dict(url="url", title="title", list_date="2026-09-30", detail_date="2026-10-02", detail_date_source="header")
        failure = dict(common, status="detail_failed", reason="busy")
        self.assertEqual(partial["issues"][1], dict(failure, column="policy", failure_kind="http", http_status=503))
        self.assertEqual(partial["boundary_date_checks"], [
            dict(failure, included_date=""),
            dict(common, status="included", reason="", included_date="2026-10-03"),
        ])
        task.put("candidate", "partial", "y", dict(status="excluded"))
        updated = task.summary()["sources"][0]
        self.assertEqual(updated["counts"]["excluded"], 1)
        self.assertEqual(updated["counts"]["detail_failed"], 0)
        self.assertEqual(len(updated["boundary_date_checks"]), 1)
        self.assertEqual(len(updated["issues"]), 3)

    def test_writer_commit_between_selects_does_not_mix_snapshots(self):
        task = TaskState(self.path, {"sources": [{"name": "site"}]})
        task.put("source", "site", "state", {"finished": False})
        task.put("page", "site", "list", {"status": "pending"})
        task.put("candidate", "site", "item", {"status": "pending"})
        before = task.summary()
        connect = sqlite3.connect
        with closing(connect(self.path)) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
            reads = []

            def trace(sql):
                if sql.lstrip().upper().startswith("SELECT"):
                    reads.append(sql)
                    if len(reads) == 2:
                        with writer:
                            writer.executemany("UPDATE entries SET payload=? WHERE kind=?", [
                                ('{"finished":true}', "source"),
                                ('{"status":"complete"}', "page"),
                                ('{"status":"included"}', "candidate"),
                            ])

            def reader(*args, **kwargs):
                db = connect(*args, **kwargs)
                db.set_trace_callback(trace)
                return db

            with patch("gov_report.task_state.sqlite3.connect", side_effect=reader):
                self.assertEqual(task.summary(), before)
        after = task.summary()
        self.assertEqual(after["complete"], 1)
        self.assertEqual(after["counts"]["included"], 1)
        self.assertEqual(after["sources"][0]["issues"], [])
