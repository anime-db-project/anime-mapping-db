"""Collect projected pages without conflicting identities."""

from __future__ import annotations


def collect_pages(pages):
    rows = {}
    for page in pages:
        for row in page:
            native = row["id"]
            if native in rows:
                if rows[native] != row:
                    raise ValueError("Conflicting catalogue identity")
                continue
            rows[native] = row
    if not rows:
        raise ValueError("Empty dynamic catalogue")
    return list(rows.values())
