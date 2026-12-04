"""animelib native catalogue."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids, positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed


from anime_mapping_db.collectors._native_common import (
    slug_id,
    _external,
    _link,
    _read,
    _download,
)


def fetch_animelib(
    client: httpx.Client,
    url: str,
    *,
    max_pages: int | None = None,
    previous: list[dict] | None = None,
    detail_limit: int = 0,
) -> list[dict]:
    paced = PacedClient(client, load_policy("animelib"))
    rows = []
    seen = set()
    per_page = None
    page = 1
    while True:
        payload = paced.get(
            url,
            params={
                "page": page,
                "site_id[]": 5,
                "sort_by": "name",
                "sort_type": "asc",
            },
        ).json()
        items = payload["data"]
        meta = payload["meta"]
        links = payload["links"]
        size = meta["per_page"]
        if (
            not isinstance(items, list)
            or meta["current_page"] != page
            or type(size) is not int
            or not 1 <= size <= 1000
            or len(items) > size
            or "next" not in links
            or (per_page is not None and per_page != size)
        ):
            raise ValueError("Invalid AnimeLib pagination")
        per_page = size
        if links["next"] and len(items) != size:
            raise ValueError("Incomplete intermediate AnimeLib page")
        for item in items:
            if not isinstance(item, dict) or item.get("model") != "anime":
                raise ValueError("Unexpected AnimeLib row")
            native = positive_id(item.get("id"))
            if native is None or native in seen:
                raise ValueError("Invalid or duplicate AnimeLib ID")
            if "anilist_id" not in item and "anilist_href" not in item:
                raise ValueError("AnimeLib external ID projection missing")
            seen.add(native)
            ani = _external(item.get("anilist_id"))
            try:
                ani_url = _link(
                    item.get("anilist_href"),
                    {"anilist.co", "www.anilist.co"},
                    r"/anime/([1-9]\d*)(?:/[^/]*)?/?",
                )
            except ValueError:
                ani_url = None
                logging.warning("AnimeLib invalid AniList URL for ID %s", native)
            if ani and ani_url and ani != ani_url:
                ani = ani_url = None
            try:
                shiki = _link(
                    item.get("shikimori_href"),
                    {"shikimori.one", "shikimori.me", "shikimori.org", "shikimori.io"},
                    r"/animes/[az]?([1-9]\d*)(?:-[^/]*)?/?",
                )
            except ValueError:
                shiki = None
                logging.warning("AnimeLib invalid Shikimori URL for ID %s", native)
            row = {"id": native, "anilist": ani or ani_url, "shikimori": shiki}
            if ani_url:
                add_observed(
                    row, "anilist", ani_url, item.get("anilist_href"), "anilist_href"
                )
            if shiki:
                add_observed(
                    row,
                    "shikimori",
                    shiki,
                    item.get("shikimori_href"),
                    "shikimori_href",
                )
            if detail_limit and (slug := slug_id(item.get("slug_url"))):
                row["detail_slug"] = slug
            names = project_names(
                item,
                (
                    ("name", "und", "primary"),
                    ("rus_name", "ru", "primary"),
                    ("eng_name", "en", "primary"),
                    ("other_names", "und", "alias"),
                    ("otherNames", "und", "alias"),
                ),
            )
            if names:
                row["title_names"] = names
            rows.append(row)
        if not links["next"] or (max_pages is not None and page >= max_pages):
            break
        page += 1
    if detail_limit:
        enrich_animelib_titles(paced, url, rows, previous or [], detail_limit)
    logging.info("AnimeLib catalogue: %d records in %d pages", len(rows), page)
    return rows


def enrich_animelib_titles(
    paced: PacedClient, url: str, rows: list[dict], previous: list[dict], limit: int
) -> None:
    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=30)).isoformat()
    old = {(row["id"], row.get("detail_slug")): row for row in previous}
    fields = (
        ("name", "und", "primary"),
        ("rus_name", "ru", "primary"),
        ("eng_name", "en", "primary"),
        ("otherNames", "und", "alias"),
        ("other_names", "und", "alias"),
    )
    for row in rows:
        prior = old.get((row["id"], row.get("detail_slug")), {})
        checked = prior.get("details_checked")
        if not isinstance(checked, str):
            continue
        try:
            date.fromisoformat(checked)
        except ValueError:
            continue
        row["details_checked"] = checked
        row.setdefault("title_names", []).extend(
            name
            for name in prior.get("title_names", [])
            if name.get("field") in {"detail." + field[0] for field in fields}
        )
    pending = sorted(
        (
            row
            for row in rows
            if row.get("detail_slug") and row.get("details_checked", "") < cutoff
        ),
        key=lambda row: (row.get("details_checked", ""), int(row["id"])),
    )
    budget = min(max(0, limit), max(0, paced.policy.max_requests - paced.requests - 1))
    for row in pending[:budget]:
        try:
            item = paced.get(
                url.rstrip("/") + "/" + quote(row["detail_slug"], safe=""),
                params={"fields[]": ["eng_name", "otherNames"]},
            ).json()["data"]
            if positive_id(item.get("id")) != row["id"]:
                raise ValueError("AnimeLib detail identity mismatch")
            names = project_names(item, fields)
            if not names:
                raise ValueError("AnimeLib detail name projection missing")
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            AttributeError,
            TypeError,
        ) as exc:
            logging.warning(
                "AnimeLib detail enrichment stopped: %s", type(exc).__name__
            )
            break
        row["title_names"] = [
            name
            for name in row.get("title_names", [])
            if not name["field"].startswith("detail.")
        ]
        for name in names:
            name["field"] = "detail." + name["field"]
            row["title_names"].append(name)
        row["details_checked"] = today.isoformat()


def download_animelib(
    url: str, target: Path, *, timeout: float, previous_path: Path | None = None
) -> None:
    previous = (
        json.loads(previous_path.read_text(encoding="utf-8"))
        if previous_path is not None
        else []
    )
    limit = int(os.environ.get("MAPPINGS_ANIMELIB_DETAIL_LIMIT") or "100")
    _download(
        url,
        target,
        timeout,
        lambda client, endpoint: fetch_animelib(
            client, endpoint, previous=previous, detail_limit=limit
        ),
        {"Site-Id": "5", "Referer": "https://v5.animelib.org/"},
    )


def import_animelib(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _read(path), conn, namespace="animelib", lineage="animelib-native", weight=85
    )
