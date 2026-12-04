"""AnimeOn native metadata catalogue and bounded detail refresh."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids, positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.work_catalogue import related

URL = "https://api.animeon.cloud/api/anime"
PAGE_SIZE = 50
DETAIL_BATCH = 1500
DETAIL_REFRESH_DAYS = 30
# Only explicit title-level metadata fields, never playback URLs.
REFERENCE_SCOPES = {
    "shikimori": "title",
    "mal": "title",
    "anilist": "title",
    "kitsu": "title",
    "imdb": "series_or_title",
    "kinopoisk": "series_or_title",
    "kodik": "material",
    "worldart": "unverified_title_scope",
    "tmdb": "unverified_title_scope",
    "alloha": "unverified_title_scope",
    "animeon_franchise": "franchise",
}
_FIELD_NAMES = {
    "shikimori": "shikimori_id",
    "mal": "mal_id",
    "anilist": "anilist_id",
    "kitsu": "kitsu_id",
    "imdb": "imdb_id",
    "kinopoisk": "kinopoisk_id",
    "kodik": "kodik_id",
    "worldart": "worldart_id",
    "tmdb": "tmdb_id",
    "alloha": "alloha_id",
}


def native_id(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{24}", value):
        return value
    return None


def _slug(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,500}", value):
        raise ValueError("Invalid AnimeOn catalogue slug")
    return value


def _reference(provider: str, value: object) -> str | None:
    if (
        value is None
        or value == ""
        or (type(value) in (str, int) and value in (0, "0"))
    ):
        return None
    if provider == "imdb":
        valid = isinstance(value, str) and re.fullmatch(r"tt[0-9]{5,15}", value)
    elif provider == "kodik":
        valid = isinstance(value, str) and re.fullmatch(
            r"[a-z][a-z0-9-]{0,40}-[1-9][0-9]*", value
        )
    elif provider == "animeon_franchise":
        valid = native_id(value) is not None
    elif provider == "alloha":
        valid = isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value)
        valid = valid or positive_id(value) is not None
    else:
        valid = positive_id(value) is not None
    if not valid:
        raise ValueError(f"Invalid AnimeOn {provider} reference")
    return str(value)


def _project(item: object) -> dict:
    if not isinstance(item, dict):
        raise ValueError("Invalid AnimeOn catalogue item")
    native = native_id(item.get("id"))
    if not native or "shikimori_id" not in item:
        raise ValueError("Missing AnimeOn title identity")
    row = {"id": native, "slug": _slug(item.get("anime_url"))}
    names = project_names(
        item,
        (
            ("title", "und", "primary"),
            ("title_orig", "und", "original"),
            ("other_title", "und", "alias"),
        ),
    )
    if names:
        row["title_names"] = names
    for provider, field in _FIELD_NAMES.items():
        if field in item:
            try:
                row[provider] = _reference(provider, item[field])
            except ValueError:
                logging.warning(
                    "AnimeOn ignored invalid %s reference for native ID %s",
                    provider,
                    native,
                )
                row[provider] = None
    franchise = item.get("franchise")
    if isinstance(franchise, dict) and "id" in franchise:
        row["animeon_franchise"] = _reference("animeon_franchise", franchise["id"])
    if row.get("animeon_franchise") and isinstance(franchise, dict):
        names = project_names(
            franchise,
            (
                ("name", "und", "primary"),
                ("title", "und", "primary"),
                ("title_orig", "und", "original"),
            ),
        )
        if names:
            related(
                row,
                "animeon_franchise",
                row["animeon_franchise"],
                "has_member",
                "franchise.id",
                reverse=True,
                names=names,
            )
    return row


def _validate_snapshot(rows: object) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty AnimeOn snapshot")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not native_id(row.get("id")):
            raise ValueError("Invalid AnimeOn snapshot ID")
        if row["id"] in seen or "shikimori" not in row:
            raise ValueError("Duplicate or unrecognized AnimeOn snapshot row")
        seen.add(row["id"])
        _slug(row.get("slug"))
        for field in ("slug_aliases", "id_aliases"):
            aliases = row.get(field, [])
            if not isinstance(aliases, list):
                raise ValueError("Invalid AnimeOn alias history")
            for alias in aliases:
                if field == "slug_aliases":
                    _slug(alias)
                elif not native_id(alias):
                    raise ValueError("Invalid historical AnimeOn ID")
        for provider in REFERENCE_SCOPES:
            if provider in row:
                _reference(provider, row[provider])
        if "detail_checked" in row:
            date.fromisoformat(row["detail_checked"])
    return rows


def fetch_catalogue(
    client: httpx.Client,
    *,
    previous: list[dict] | None = None,
    today: date | None = None,
    detail_batch: int = DETAIL_BATCH,
) -> list[dict]:
    if not 0 <= detail_batch <= DETAIL_BATCH:
        raise ValueError("Invalid AnimeOn detail budget")
    today = today or date.today()
    previous_by_id = (
        {row["id"]: row for row in _validate_snapshot(previous)} if previous else {}
    )
    paced = PacedClient(client, load_policy("animeon"))
    page = 1
    total = None
    rows = []
    seen = set()
    slugs = set()
    while True:
        payload = paced.get(URL, params={"page": page}).json()
        if not isinstance(payload, dict):
            raise ValueError("Invalid AnimeOn response")
        count = payload.get("total_count")
        pages = payload.get("total_pages")
        items = payload.get("items")
        if (
            type(count) is not int
            or count <= 0
            or count > 100_000
            or type(pages) is not int
            or pages != (count + PAGE_SIZE - 1) // PAGE_SIZE
            or type(payload.get("page")) is not int
            or payload["page"] != page
            or (total is not None and count != total)
            or not isinstance(items, list)
            or len(items) != min(PAGE_SIZE, count - (page - 1) * PAGE_SIZE)
        ):
            raise ValueError("Incomplete or changed AnimeOn pagination")
        total = count
        for item in items:
            row = _project(item)
            if row["id"] in seen or row["slug"] in slugs:
                raise ValueError("Duplicate AnimeOn catalogue ID or slug")
            seen.add(row["id"])
            slugs.add(row["slug"])
            old = previous_by_id.get(row["id"])
            if (
                old
                and old["slug"] == row["slug"]
                and old["shikimori"] == row["shikimori"]
            ):
                # Catalogue data wins; only retain previously fetched detail fields.
                row = {**old, **row}
            rows.append(row)
        if page == pages:
            break
        page += 1
    if len(rows) != total or not any(row["shikimori"] for row in rows):
        raise ValueError("Incomplete AnimeOn catalogue or missing external IDs")
    # A slug may change while the native title and Shikimori identity stay fixed.
    # Recover retired native IDs only with the same unique anchor AND slug.
    from collections import Counter

    old_counts = Counter(row.get("shikimori") for row in previous_by_id.values())
    new_counts = Counter(row.get("shikimori") for row in rows)
    old_by_anchor = {
        row["shikimori"]: row
        for row in previous_by_id.values()
        if row.get("shikimori") and old_counts[row["shikimori"]] == 1
    }
    for row in rows:
        old = previous_by_id.get(row["id"])
        replaced = False
        if old is None and row.get("shikimori") and new_counts[row["shikimori"]] == 1:
            candidate = old_by_anchor.get(row["shikimori"])
            if (
                candidate
                and candidate["id"] not in seen
                and candidate["slug"] == row["slug"]
            ):
                old = candidate
                replaced = True
        if (
            old is None
            or not row.get("shikimori")
            or old["shikimori"] != row["shikimori"]
        ):
            continue
        old_slugs = {*old.get("slug_aliases", []), old["slug"]} - {row["slug"]}
        old_ids = set(old.get("id_aliases", []))
        if replaced:
            old_ids.add(old["id"])
        if old_slugs:
            row["slug_aliases"] = sorted(old_slugs)
        if old_ids - {row["id"]}:
            row["id_aliases"] = sorted(old_ids - {row["id"]})
    cutoff = (today - timedelta(days=DETAIL_REFRESH_DAYS)).isoformat()
    due = sorted(
        (row for row in rows if row.get("detail_checked", "") <= cutoff),
        key=lambda row: (row.get("detail_checked", ""), row["id"]),
    )
    for row in due[:detail_batch]:
        try:
            detail = _project(paced.get(URL + "/" + quote(row["slug"], safe="")).json())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 410):
                raise
            logging.warning("AnimeOn title detail unavailable: %s", row["id"])
            # Keep previous valid detail values. Retry later, not in a tight loop.
            row["detail_checked"] = today.isoformat()
            row["detail_status"] = "unavailable"
            continue
        if any(detail[key] != row[key] for key in ("id", "slug")) or (
            detail.get("shikimori") is not None
            and detail["shikimori"] != row["shikimori"]
        ):
            raise ValueError("AnimeOn detail identity disagrees with catalogue")
        for provider in REFERENCE_SCOPES:
            if provider in detail and (
                provider != "shikimori" or detail[provider] is not None
            ):
                row[provider] = detail[provider]
        if detail.get("title_names"):
            by_name = {
                (name["name"], name["language"], name["kind"], name["field"]): name
                for name in [*row.get("title_names", []), *detail["title_names"]]
            }
            row["title_names"] = [by_name[key] for key in sorted(by_name)]
        row["detail_checked"] = today.isoformat()
        row["detail_status"] = "ok"
    logging.info(
        "AnimeOn catalogue: %d titles, %d details checked, %d requests",
        len(rows),
        sum(row.get("detail_status") == "ok" for row in rows),
        paced.requests,
    )
    return sorted(rows, key=lambda row: row["id"])


def download_animeon(
    url: str, target: Path, *, timeout: float, previous_path: Path | None = None
) -> None:
    if url != URL:
        raise ValueError("Unexpected AnimeOn endpoint")
    previous = (
        _validate_snapshot(json.loads(previous_path.read_text(encoding="utf-8")))
        if previous_path is not None
        else None
    )
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={"Accept": "application/json", "User-Agent": user_agent()},
    ) as client:
        rows = fetch_catalogue(client, previous=previous)
    target.write_text(
        json.dumps(rows, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )


def read_rows(path: Path) -> list[dict]:
    return _validate_snapshot(json.loads(path.read_text(encoding="utf-8")))


def import_animeon(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        read_rows(path),
        conn,
        namespace="animeon",
        lineage="animeon-native",
        native_id=native_id,
        anchor_providers=("mal", "anilist", "shikimori", "kitsu"),
    )


from contextlib import closing
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.collectors._reference_storage import _copy_previous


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
