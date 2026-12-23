"""Conservative date-window stopping for chronologically ordered list pages."""

from __future__ import annotations

import hashlib
import re


class EmptyDirectoryWindow:
    """Guard against static pagers returning the same navigation shell forever."""

    def __init__(self):
        self.chains = {}

    def observe(self, chain, url, html, next_urls, eligible):
        previous, fingerprint, streak = self.chains.pop(chain, (None, None, 0))
        if not eligible or len(next_urls) != 1:
            return False
        from .parser import navigation_soup
        soup = navigation_soup(html)
        # Include the raw links, even those excluded as external or unrecognised.
        # Equal counts of parsed links alone say nothing about page identity.
        for node in soup.find_all("a"):
            if (re.fullmatch(r"上一页|上页|下一页|下页|next|prev(?:ious)?|[<>»«]+",
                             node.get_text(strip=True), re.I)
                    or {"next","prev"}.intersection(node.get("rel",[]))):
                node.decompose()
        links = [(a.get("href"), a.get("onclick"), a.get("value"), a.get("title"))
                 for a in soup.select("a,area[href],[onclick],select option[value]")]
        text = " ".join(soup.stripped_strings)
        if not links or not text:
            return False
        current = hashlib.sha256(repr((text,links)).encode("utf-8", errors="replace")).digest()
        streak = streak+1 if url == previous and current == fingerprint else 1
        self.chains[chain] = (next_urls[0], current, streak)
        return streak == 3


class DateWindow:
    def __init__(self, enabled: bool = False, minimum_pages: int = 3, old_pages_required: int = 2):
        self.enabled = enabled
        self.minimum_pages = max(3, minimum_pages)
        self.old_pages_required = max(2, old_pages_required)
        self.pages = 0
        self.old_pages = 0
        self.last_date = None
        self.disabled = False
        self.reason = ""

    def observe(self, items, start) -> bool:
        if not self.enabled or self.disabled:
            return False
        self.reason = ""
        ordinary = [item for item in items if not item.pinned]
        # Do not infer chronological order from URL dates, one-row pages or missing dates;
        # reset streak without permanently poisoning subsequent clean AJAX/pagination pages.
        if len(ordinary) < 2 or any(not item.date_reliable or item.publish_date is None for item in ordinary):
            self.pages = 0
            self.old_pages = 0
            self.last_date = None
            self.reason = "日期不足以确认倒序，继续翻页"
            return False
        dates = [item.publish_date for item in ordinary]
        if any(a < b for a, b in zip(dates, dates[1:])) or (self.last_date and self.last_date < dates[0]):
            self.disabled = True
            self.reason = "发现日期乱序，继续翻页"
            return False
        self.last_date = dates[-1]
        self.pages += 1
        self.old_pages = self.old_pages + 1 if all(date < start for date in dates) else 0
        return self.pages >= self.minimum_pages and self.old_pages >= self.old_pages_required
