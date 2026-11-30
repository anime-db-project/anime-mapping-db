"""Non-equivalence catalogue references, intentionally outside the AMDB graph."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from anime_mapping_db.collectors.animeon import REFERENCE_SCOPES, read_rows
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
    create_kodik_tables(conn)
    if snapshot is None:
        _copy_previous(conn, previous_db, "kodik")
        _copy_previous(conn, previous_db, "kodik_translation")
        _copy_kodik_tables(conn, previous_db)
        return
    from anime_mapping_db.collectors.kodik_materials import validate_rows

    rows = validate_rows(json.loads(snapshot.read_text(encoding="utf-8")))
    conn.executemany(
        "INSERT OR IGNORE INTO kodik_material_ids VALUES (?, ?)",
        (
            (row["id"], "anime-serial" if row["id"].startswith("serial-") else "anime")
            for row in rows
        ),
    )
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


def create_kodik_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS kodik_translation_types (
            translation_id TEXT NOT NULL, type TEXT NOT NULL,
            PRIMARY KEY(translation_id, type)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS kodik_material_ids (
            material_id TEXT PRIMARY KEY, material_type TEXT NOT NULL
        ) WITHOUT ROWID;
        CREATE VIEW IF NOT EXISTS kodik_materials AS
            SELECT m.material_id, m.material_type, r.target_id AS translation_id
            FROM kodik_material_ids m LEFT JOIN source_references r
            ON r.source_provider='kodik' AND r.source_id=m.material_id
            AND r.target_provider='kodik_translation';
        CREATE VIEW IF NOT EXISTS kodik_translations AS
            SELECT DISTINCT l.external_id AS translation_id, l.label AS title, t.type
            FROM identifier_labels l LEFT JOIN kodik_translation_types t
            ON t.translation_id=l.external_id
            WHERE l.namespace='kodik_translation';
    """)


def _copy_kodik_tables(conn: sqlite3.Connection, previous_db: Path | None) -> None:
    if previous_db is None or not previous_db.is_file():
        return
    conn.execute("ATTACH DATABASE ? AS prior_kodik", (str(previous_db.resolve()),))
    try:
        for table in ("kodik_translation_types", "kodik_material_ids"):
            if conn.execute(
                "SELECT 1 FROM prior_kodik.sqlite_master WHERE type IN ('table','view') AND name=?",
                (table,),
            ).fetchone():
                conn.execute(
                    f"INSERT OR IGNORE INTO {table} SELECT * FROM prior_kodik.{table}"
                )
        conn.commit()
    finally:
        conn.execute("DETACH DATABASE prior_kodik")


def write_kodik_dictionary(
    conn: sqlite3.Connection, snapshot: Path | None, previous_db: Path | None = None
) -> None:
    create_identifier_tables(conn)
    create_kodik_tables(conn)
    if snapshot is None:
        if previous_db is not None and previous_db.is_file():
            with closing(
                sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
            ) as prior:
                if prior.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='identifier_labels' AND type IN ('table','view')"
                ).fetchone():
                    conn.executemany(
                        "INSERT OR IGNORE INTO identifier_labels VALUES (?, ?, ?, ?)",
                        prior.execute(
                            "SELECT * FROM identifier_labels WHERE dataset='kodik_translations'"
                        ),
                    )
        return
    from anime_mapping_db.collectors.kodik_dictionary import validate_dictionary

    rows = validate_dictionary(json.loads(snapshot.read_text(encoding="utf-8")))
    conn.executemany(
        "INSERT OR IGNORE INTO identifier_labels VALUES (?, ?, ?, ?)",
        (
            ("kodik_translation", row["id"], row["title"], "kodik_translations")
            for row in rows
        ),
    )
    conn.executemany(
        "INSERT OR IGNORE INTO kodik_translation_types VALUES (?, ?)",
        ((row["id"], row["type"]) for row in rows if row.get("type")),
    )


def write_aniliberty_aliases(
    conn: sqlite3.Connection, snapshot: Path | None, previous_db: Path | None = None
) -> None:
    create_identifier_tables(conn)
    if snapshot is None:
        _copy_previous(conn, previous_db, "aniliberty")
        return
    from anime_mapping_db.collectors.malsync_native import slug_id
    from anime_mapping_db.native_ids import positive_id

    rows = json.loads(snapshot.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO identifier_aliases VALUES (?, ?, ?, ?, ?, ?)",
        (
            (
                "aniliberty_slug",
                row["slug"],
                "aniliberty",
                row["id"],
                "current",
                "aniliberty",
            )
            for row in rows
            if slug_id(row.get("slug")) and positive_id(row.get("id"))
        ),
    )
