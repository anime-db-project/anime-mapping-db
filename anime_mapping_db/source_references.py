"""Non-equivalence catalogue references, intentionally outside the AMDB graph."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from anime_mapping_db.animeon import REFERENCE_SCOPES, read_rows
from anime_mapping_db.identifier_types import create_identifier_tables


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
                "SELECT 1 FROM prior_refs.sqlite_master WHERE type='table' AND name=?",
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


def write_animeon_references(
    conn: sqlite3.Connection, snapshot: Path | None, previous_db: Path | None = None
) -> None:
    create_identifier_tables(conn)
    if snapshot is None:
        _copy_previous(conn, previous_db, "animeon")
        return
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
    aliases = []
    for row in rows:
        aliases.append(
            ("animeon_slug", row["slug"], "animeon", row["id"], "current", "animeon")
        )
        for field, namespace in (
            ("slug_aliases", "animeon_slug"),
            ("id_aliases", "animeon"),
        ):
            for value in row.get(field, []):
                if value != (row["slug"] if field == "slug_aliases" else row["id"]):
                    aliases.append(
                        (
                            namespace,
                            value,
                            "animeon",
                            row["id"],
                            "historical",
                            "animeon",
                        )
                    )
    conn.executemany(
        "INSERT OR IGNORE INTO identifier_aliases VALUES (?, ?, ?, ?, ?, ?)", aliases
    )
    conn.commit()


def write_kodik_references(
    conn: sqlite3.Connection, snapshot: Path | None, previous_db: Path | None = None
) -> None:
    create_identifier_tables(conn)
    if snapshot is None:
        _copy_previous(conn, previous_db, "kodik")
        _copy_previous(conn, previous_db, "kodik_translation")
        return
    from anime_mapping_db.kodik_materials import validate_rows

    rows = validate_rows(json.loads(snapshot.read_text(encoding="utf-8")))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS kodik_translation_types (
            translation_id TEXT NOT NULL, type TEXT NOT NULL,
            PRIMARY KEY(translation_id, type)
        ) WITHOUT ROWID
    """)
    conn.executemany(
        "INSERT OR IGNORE INTO kodik_translation_types VALUES (?, ?)",
        (
            (row["kodik_translation"], row["translation_type"])
            for row in rows
            if row.get("kodik_translation") and row.get("translation_type")
        ),
    )
    scopes = {
        "shikimori": "title_reference",
        "imdb": "series_or_title",
        "kinopoisk": "series_or_title",
        "kodik_translation": "translation",
        "worldart": "unverified_title_scope",
    }
    conn.executemany(
        "INSERT INTO source_references VALUES (?, ?, ?, ?, ?)",
        (
            ("kodik", row["id"], provider, row[provider], scope)
            for row in rows
            for provider, scope in scopes.items()
            if row.get(provider)
        ),
    )
    conn.executemany(
        "INSERT OR IGNORE INTO identifier_labels VALUES (?, ?, ?, ?)",
        (
            (
                "kodik_translation",
                row["kodik_translation"],
                row["translation_name"],
                "kodik",
            )
            for row in rows
            if row.get("kodik_translation") and row.get("translation_name")
        ),
    )
    conn.commit()
