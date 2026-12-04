"""Kodik materials, names, references and translation dictionary."""

from __future__ import annotations


import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed


import json
import os
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import clean_name


def next_cursor(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 8192:
        raise ValueError("Invalid Kodik continuation")
    try:
        parts = urlsplit(value)
        fields = parse_qs(parts.query, max_num_fields=32)
        if (
            parts.scheme != "https"
            or parts.netloc != "kodik-api.com"
            or parts.path != "/list"
            or parts.fragment
        ):
            raise ValueError("Unexpected Kodik continuation endpoint")
        cursors = fields.get("next", [])
        if len(cursors) != 1 or not re.fullmatch(
            r"[A-Za-z0-9_+/=-]{1,4096}", cursors[0]
        ):
            raise ValueError("Invalid Kodik continuation cursor")
        return cursors[0]
    except ValueError:
        raise ValueError("Invalid Kodik continuation") from None


def project(row: dict) -> tuple[str, str | None, str | None, str | None, str | None]:
    material = row.get("id")
    kind = row.get("type")
    prefix = {"anime": "movie-", "anime-serial": "serial-"}.get(kind)
    if (
        prefix is None
        or not isinstance(material, str)
        or not material.startswith(prefix)
        or positive_id(material.removeprefix(prefix)) is None
    ):
        raise ValueError("Unexpected Kodik anime material ID or type")
    translation = row.get("translation")
    translation_id = (
        positive_id(translation.get("id")) if isinstance(translation, dict) else None
    )
    imdb = row.get("imdb_id")
    return (
        material,
        positive_id(row.get("shikimori_id")),
        positive_id(row.get("kinopoisk_id")),
        imdb if isinstance(imdb, str) and re.fullmatch(r"tt[0-9]+", imdb) else None,
        translation_id,
    )


MATERIALS_URL = "https://kodik-api.com/list"
PAGE_SIZE = 100


def worldart_id(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    url = urlsplit(value)
    if url.scheme not in ("http", "https") or url.hostname not in (
        "world-art.ru",
        "www.world-art.ru",
    ):
        return None
    if url.path != "/animation/animation.php":
        return None
    ids = parse_qs(url.query).get("id", [])
    return positive_id(ids[0]) if len(ids) == 1 else None


def validate_rows(rows: object) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty Kodik material snapshot")
    seen = set()
    for row in rows:
        native = row["id"]
        if not isinstance(native, str) or not re.fullmatch(
            r"(?:movie|serial)-[1-9][0-9]*", native
        ):
            raise ValueError("Invalid Kodik material ID")
        if native in seen:
            raise ValueError("Duplicate Kodik material")
        seen.add(native)
        for key in ("shikimori", "kinopoisk", "kodik_translation"):
            if row.get(key) is not None and positive_id(row[key]) is None:
                raise ValueError("Invalid Kodik reference")
        if row.get("imdb") is not None and not re.fullmatch(r"tt[0-9]+", row["imdb"]):
            raise ValueError("Invalid Kodik IMDb reference")
        name = row.get("translation_name")
        if name is not None and (
            not isinstance(name, str) or not 1 <= len(name) <= 300
        ):
            raise ValueError("Invalid Kodik translation name")
    return rows


def fetch_catalogue(client: httpx.Client, token: str) -> list[dict]:
    if not token.strip():
        raise ValueError("Kodik requires a provider-issued API token")
    paced = PacedClient(client, load_policy("kodik_materials"))
    rows = []
    seen_ids = set()
    cursors = set()
    cursor = None
    while True:
        form = {
            "token": token,
            "types": "anime,anime-serial",
            "limit": str(PAGE_SIZE),
            "with_material_data": "false",
        }
        if cursor:
            form["next"] = cursor
        try:
            payload = paced.post(MATERIALS_URL, data=form).json()
        except (httpx.HTTPError, ValueError):
            raise ValueError("Kodik metadata request failed") from None
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("results"), list)
            or len(payload["results"]) > PAGE_SIZE
            or "next_page" not in payload
        ):
            raise ValueError("Invalid Kodik catalogue response")
        for item in payload["results"]:
            material, shiki, kp, imdb, translation = project(item)
            if material in seen_ids:
                raise ValueError("Duplicate Kodik material across pages")
            seen_ids.add(material)
            info = item.get("translation") or {}
            title = info.get("title") if isinstance(info, dict) else None
            rows.append(
                {
                    "id": material,
                    "shikimori": shiki,
                    "kinopoisk": kp,
                    "imdb": imdb,
                    "kodik_translation": translation,
                    "worldart": worldart_id(item.get("worldart_link")),
                    "translation_type": info.get("type")
                    if info.get("type") in ("voice", "subtitles")
                    else None,
                    "title_names": project_names(
                        item,
                        (
                            ("title", "und", "primary"),
                            ("title_orig", "und", "original"),
                            ("other_title", "und", "alias"),
                        ),
                    ),
                    "translation_name": title.strip()
                    if isinstance(title, str) and title.strip()
                    else None,
                }
            )
            if rows[-1]["worldart"]:
                add_observed(
                    rows[-1],
                    "worldart",
                    rows[-1]["worldart"],
                    item.get("worldart_link"),
                    "worldart_link",
                )
        cursor = next_cursor(payload["next_page"])
        if cursor is None:
            break
        if cursor in cursors or not payload["results"]:
            raise ValueError("Kodik cursor did not advance")
        cursors.add(cursor)
    return sorted(validate_rows(rows), key=lambda row: row["id"])


def download_kodik(url: str, target: Path, *, timeout: float) -> None:
    if (
        url != MATERIALS_URL
        or os.environ.get("MAPPINGS_KODIK_PERMISSION_CONFIRMED") != "1"
    ):
        raise ValueError("Kodik material collection requires confirmed permission")
    token = os.environ.get("MAPPINGS_KODIK_API_TOKEN", "")
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={"Accept": "application/json", "User-Agent": user_agent()},
    ) as client:
        rows = fetch_catalogue(client, token)
    target.write_text(
        json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )


def import_kodik(path: Path, _conn: sqlite3.Connection):
    # Record the verified snapshot in datasets, but create no equivalence edges.
    validate_rows(json.loads(path.read_text(encoding="utf-8")))
    return iter(())


DICTIONARY_URL = "https://kodik-api.com/translations/v2"


def validate_dictionary(rows: object) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty Kodik translation directory")
    for row in rows:
        if (
            not isinstance(row, dict)
            or not positive_id(row.get("id"))
            or not clean_name(row.get("title"))
        ):
            raise ValueError("Invalid Kodik translation directory row")
        if row.get("type") not in (None, "voice", "subtitles"):
            raise ValueError("Invalid Kodik translation type")
    return rows


def fetch_dictionary(client: httpx.Client, token: str) -> list[dict]:
    if not token.strip():
        raise ValueError("Kodik translation directory requires an authorized token")
    paced = PacedClient(client, load_policy("kodik_translations"))
    try:
        payload = paced.post(
            DICTIONARY_URL, data={"token": token, "types": "anime,anime-serial"}
        ).json()
    except (httpx.HTTPError, ValueError):
        raise ValueError("Kodik translation directory request failed") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("Invalid Kodik translation directory response")
    rows = []
    for item in payload["results"]:
        kind = item.get("translation_type", item.get("type"))
        rows.append(
            {
                "id": positive_id(item.get("id")),
                "title": clean_name(item.get("title")),
                "type": kind if kind in ("voice", "subtitles") else None,
            }
        )
    return sorted(
        validate_dictionary(rows),
        key=lambda row: (row["id"], row["title"], row.get("type") or ""),
    )


def download_dictionary(url: str, target: Path, *, timeout: float) -> None:
    if (
        url != DICTIONARY_URL
        or os.environ.get("MAPPINGS_KODIK_PERMISSION_CONFIRMED") != "1"
    ):
        raise ValueError("Kodik directory requires confirmed permission")
    token = os.environ.get("MAPPINGS_KODIK_API_TOKEN", "")
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={"Accept": "application/json", "User-Agent": user_agent()},
    ) as client:
        rows = fetch_dictionary(client, token)
    target.write_text(
        json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )


def import_dictionary(path: Path, _conn):
    validate_dictionary(json.loads(path.read_text(encoding="utf-8")))
    return iter(())


from contextlib import closing
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.collectors._reference_storage import _copy_previous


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
