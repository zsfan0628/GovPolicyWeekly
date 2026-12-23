"""Successful article snapshots shared across date ranges; never caches network failures."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .parser import Article, LinkItem


class ArticleCache:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "articles.sqlite3"
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("CREATE TABLE IF NOT EXISTS articles "
                               "(url TEXT PRIMARY KEY, fetched REAL NOT NULL, payload TEXT NOT NULL)")
            connection.execute("CREATE TABLE IF NOT EXISTS parsed_lists "
                               "(url TEXT PRIMARY KEY, digest TEXT NOT NULL, updated REAL NOT NULL, payload TEXT NOT NULL)")
            connection.execute("DELETE FROM parsed_lists WHERE updated < ?", (time.time() - 7 * 86400,))

    def get_list(self, url, digest):
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT payload FROM parsed_lists WHERE url=? AND digest=?", (url, digest)).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row[0])
            links = []
            for item in data["links"]:
                if item["publish_date"]:
                    item["publish_date"] = datetime.fromisoformat(item["publish_date"])
                item["list_dates"] = tuple(item["list_dates"])
                links.append(LinkItem(**item))
            return links, data["pages"], data["empty"]
        except (ValueError, KeyError, TypeError):
            return None

    def put_list(self, url, digest, links, pages, empty):
        if not links:
            return
        rows = [dict(asdict(link), publish_date=link.publish_date.isoformat() if link.publish_date else None)
                for link in links]
        payload = json.dumps(dict(links=rows, pages=pages, empty=empty), ensure_ascii=False)
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO parsed_lists VALUES (?,?,?,?)", (url, digest, time.time(), payload))

    def get(self, key: str, *, now: float | None = None) -> Article | None:
        now = time.time() if now is None else now
        with self.lock, closing(sqlite3.connect(self.path)) as connection, connection:
            row = connection.execute("SELECT fetched, payload FROM articles WHERE url = ?", (key,)).fetchone()
        if not row or now - row[0] >= 7 * 86400 or now < row[0]:
            return None
        try:
            item = json.loads(row[1])
            published = datetime.fromisoformat(item["published"]) if item["published"] else None
            # Always re-fetch recent and undated documents, including corrections to recent articles.
            if published is None or now - published.timestamp() < 2 * 86400:
                return None
            return Article(item["title"], item["url"], published, item["text"], item["attachments"], item.get("date_source", ""), item["date_evidence"])
        except (KeyError, ValueError, TypeError):
            return None

    def put(self, key: str, article: Article, *, now: float | None = None) -> None:
        payload = json.dumps({"title": article.title, "url": article.url,
                              "published": article.publish_date.isoformat() if article.publish_date else None,
                              "text": article.text, "attachments": article.attachments, "date_source": article.date_source,
                              "date_evidence":article.date_evidence}, ensure_ascii=False)
        with self.lock, closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("INSERT OR REPLACE INTO articles VALUES (?, ?, ?)",
                               (key, time.time() if now is None else now, payload))
