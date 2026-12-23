"""On-demand search of saved report bodies, without a persistent full-text index."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .archive import edition_key
from .review import checkpoint_index, matching_checkpoint, original_folder, read_records, saved_bodies


# Keep this in sync with Pearl.matchEdition, not the combined terms of a document.
_FIELDS = ("title", "agency", "summary", "number", "directions", "date", "region", "kind")
_BATCH_SIZE = 32


def _match(version, body, terms):
    metadata = " ".join(version.get(field) or "" for field in _FIELDS).lower()
    first = None
    for word, pattern in terms:
        if word in metadata:
            continue
        hit = pattern.search(body)
        if not hit:
            return None
        if first is None:
            first = hit
    if first is None:
        return None

    # Keep the original spelling and a single line of verbatim context for the reader.
    pos = first.start()
    before = body[max(0, pos - 18):pos].rsplit("\n", 1)[-1]
    after = body[pos:first.end() + 72].split("\n", 1)[0]
    return {"snippet": (before + after).strip(), "word": first.group()}


def _batches(versions, records):
    # A report may have been reordered or replaced since the catalogue was built.
    by_edition = {edition_key(row): row for row in records}
    rows, lookup = [], {}
    for version in versions:
        row = by_edition.get(version["edition"])
        url = version["url"]
        if row is None or not url:
            continue
        # saved_bodies keys its result by URL, even for distinct sources or hashes.
        if len(rows) >= _BATCH_SIZE or url in lookup:
            yield rows, lookup
            rows, lookup = [], {}
        rows.append(row)
        lookup[url] = version
    if rows:
        yield rows, lookup


def search_bodies(documents, query: str, *, runtime=None, checkpoint=None, cancelled=lambda: False) -> dict:
    """Return only extra AND matches that need a saved body, keyed by reviewKey."""
    groups = defaultdict(list)
    for doc in documents:
        for version in doc["versions"]:
            groups[version["path"]].append(version)
    result = dict(matches={}, available=0, total=sum(map(len, groups.values())), skipped=0)
    if not groups or not query.strip() or cancelled():
        return result

    terms = [(word.lower(), re.compile(re.escape(word), re.IGNORECASE))
             for word in dict.fromkeys(query.split())]
    index = checkpoint_index(checkpoint, runtime)
    for path, versions in groups.items():
        if cancelled():
            break
        folder = Path(path).parent
        try:
            records = read_records(folder)
            if not records and not (folder / "data.json").is_file():
                result["skipped"] += 1
                continue
            task = matching_checkpoint(original_folder(folder), index=index)
            if not task:
                continue
            for rows, lookup in _batches(versions, records):
                if cancelled():
                    return result
                for url, body in saved_bodies(task, rows).items():
                    if cancelled():
                        return result
                    result["available"] += 1
                    version = lookup[url]
                    hit = _match(version, body, terms)
                    if hit:
                        result["matches"][version["reviewKey"]] = hit
        except (OSError, ValueError, TypeError, RuntimeError):
            result["skipped"] += 1
    return result
