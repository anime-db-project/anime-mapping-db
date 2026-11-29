"""Non-equivalence catalogue references, intentionally outside the AMDB graph."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from anime_mapping_db.animeon import REFERENCE_SCOPES, read_rows


def write_animeon_references(
    conn: sqlite3.Connection, snapshot: Path | None, previous_db: Path | None = None
) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS source_references (
            source_provider TEXT NOT NULL,
            source_id TEXT NOT NULL,
            target_provider TEXT NOT NULL,
            target_id TEXT NOT NULL,
            relation_scope TEXT NOT NULL,
            PRIMARY KEY (source_provider, source_id, target_provider, target_id)
        ) WITHOUT ROWID
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS source_references_reverse
        ON source_references(target_provider, target_id, source_provider, source_id)
    """)
    if snapshot is not None:
        rows = read_rows(snapshot)
        conn.executemany(
            "INSERT INTO source_references VALUES (?, ?, ?, ?, ?)",
            (
                ("animeon", row["id"], provider, row[provider], scope)
                for row in rows
                for provider, scope in REFERENCE_SCOPES.items()
                if row.get(provider)
            ),
        )
    elif previous_db is not None and previous_db.is_file():
        # Local rebuilds may carry a prior independently scoped snapshot forward.
        conn.execute("ATTACH DATABASE ? AS prior_refs", (str(previous_db.resolve()),))
        try:
            if conn.execute(
                "SELECT 1 FROM prior_refs.sqlite_master WHERE type='table' AND name='source_references'"
            ).fetchone():
                conn.execute("""
                    INSERT INTO source_references SELECT *
                    FROM prior_refs.source_references WHERE source_provider='animeon'
                """)
            conn.commit()
        finally:
            conn.execute("DETACH DATABASE prior_refs")
    conn.commit()
