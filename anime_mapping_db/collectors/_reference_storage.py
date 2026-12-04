"""Shared reference snapshot retention."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def _copy_previous(
    conn: sqlite3.Connection, previous_db: Path | None, provider: str
) -> None:
    if previous_db is None or not previous_db.is_file():
        return
    conn.execute("ATTACH DATABASE ? AS prior_refs", (str(previous_db.resolve()),))
    try:
        for table, field in (
            ("source_references", "source_provider"),
            ("identifier_aliases", "canonical_provider"),
            ("identifier_labels", "namespace"),
        ):
            if conn.execute(
                "SELECT 1 FROM prior_refs.sqlite_master WHERE type IN ('table','view') AND name=?",
                (table,),
            ).fetchone():
                conn.execute(
                    f"INSERT OR IGNORE INTO {table} SELECT * FROM prior_refs.{table} "
                    f"WHERE {field}=?",
                    (provider,),
                )
        conn.commit()
    finally:
        conn.execute("DETACH DATABASE prior_refs")
