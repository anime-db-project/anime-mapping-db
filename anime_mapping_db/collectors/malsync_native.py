"""Native metadata collectors identified during the MALSync adapter audit."""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids, positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed


def slug_id(value: object) -> str | None:
    if (
        isinstance(value, str)
        and 0 < len(value) <= 256
        and value not in {".", ".."}
        and all(c.isprintable() and not c.isspace() for c in value)
        and not any(c in value for c in "/\\?#%")
    ):
        return value
    return None


def adkami_id(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[1-9]\d*-[1-9]\d*-1", value, re.ASCII):
        return value
    return None


def _external(value: object) -> str | None:
    if value is None or (type(value) in (str, int) and value in (0, "0", "")):
        return None
    result = positive_id(value)
    if result is None:
        raise ValueError("Invalid external ID")
    return result


def _link(value: object, hosts: set[str], path: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid external URL")
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or parts.hostname not in hosts
        or parts.username
        or parts.password
    ):
        raise ValueError("Unexpected external URL")
    match = re.fullmatch(path, parts.path)
    if not match:
        raise ValueError("Unexpected external ID path")
    return match[1]


def _write(target: Path, rows: list[dict]) -> None:
    if not rows or not any(
        row.get("mal") or row.get("anilist") or row.get("shikimori") for row in rows
    ):
        raise ValueError("Catalogue contains no usable external IDs")
    target.write_text(
        json.dumps(
            sorted(rows, key=lambda row: (row["id"], json.dumps(row, sort_keys=True))),
            separators=(",", ":"),
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def fetch_docchi(client: httpx.Client, url: str) -> list[dict]:
    payload = PacedClient(client, load_policy("docchi")).get(url).json()
    if not isinstance(payload, list) or not payload:
        raise ValueError("Invalid Docchi catalogue")
    rows = []
    for item in payload:
        if not isinstance(item, dict) or "mal_id" not in item:
            raise ValueError("Invalid Docchi row")
        native = slug_id(item.get("slug"))
        if native is None:
            raise ValueError("Invalid Docchi slug")
        row = {"id": native, "mal": _external(item["mal_id"])}
        names = project_names(
            item,
            (
                ("title", "und", "primary"),
                ("title_en", "en", "primary"),
                ("title_pl", "pl", "primary"),
                ("title_ja", "ja", "original"),
                ("alternative_titles", "und", "alias"),
                ("synonyms", "und", "alias"),
            ),
        )
        if names:
            row["title_names"] = names
        rows.append(row)
    logging.info("Docchi catalogue: %d records", len(rows))
    return rows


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


def _download(
    url: str,
    target: Path,
    timeout: float,
    fetch: Callable[[httpx.Client, str], list[dict]],
    headers: dict[str, str] | None = None,
) -> None:
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent(),
            **(headers or {}),
        },
    ) as client:
        rows = fetch(client, url)
    _write(target, rows)


def download_docchi(url: str, target: Path, *, timeout: float) -> None:
    _download(url, target, timeout, fetch_docchi)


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


def _read(path: Path) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(rows, list)
        or not rows
        or not all(isinstance(row, dict) for row in rows)
    ):
        raise ValueError("Invalid native ID snapshot")
    return rows


def normalize_adkami(path: Path) -> None:
    # Accept an authorized export of the syncData objects, not scraped media.
    rows = []
    for item in _read(path):
        native = adkami_id(item.get("id"))
        if native is None:
            raise ValueError("Invalid ADKami season ID")
        rows.append(
            {
                "id": native,
                "mal": _external(item.get("mal_id", item.get("mal"))),
                "anilist": _external(item.get("anilist_id", item.get("anilist"))),
            }
        )
    _write(path, rows)


def import_docchi(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _read(path),
        conn,
        namespace="docchi",
        lineage="docchi-native",
        native_id=slug_id,
        weight=85,
    )


def import_animelib(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _read(path), conn, namespace="animelib", lineage="animelib-native", weight=85
    )


def import_adkami(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _read(path),
        conn,
        namespace="adkami_season",
        lineage="adkami-native",
        native_id=adkami_id,
        weight=85,
    )


_SYNCDATA_VALIDATORS = {
    "aniyan": positive_id,
    "anidream": slug_id,
    "aninexus": positive_id,
}


def _syncdata_rows(path: Path, provider: str) -> list[dict]:
    validate = _SYNCDATA_VALIDATORS[provider]
    rows = []
    for item in _read(path):
        native = validate(item.get("anime_id", item.get("id")))
        if native is None:
            raise ValueError(f"Invalid {provider} native ID")
        mal_values = {
            value
            for key in ("myanimelist_id", "mal_id", "mal")
            if (value := _external(item.get(key))) is not None
        }
        ani_values = {
            value
            for key in ("anilist_id", "anilist")
            if (value := _external(item.get(key))) is not None
        }
        if len(mal_values) > 1 or len(ani_values) > 1:
            raise ValueError(f"Contradictory {provider} snapshot row")
        rows.append(
            {
                "id": native,
                "mal": next(iter(mal_values), None),
                "anilist": next(iter(ani_values), None),
                **(
                    {"title_names": item["title_names"]}
                    if isinstance(item.get("title_names"), list)
                    else {}
                ),
                **(
                    {"title_urls": item["title_urls"]}
                    if isinstance(item.get("title_urls"), list)
                    else {}
                ),
            }
        )
    return rows


def normalize_syncdata(path: Path, provider: str) -> None:
    _write(path, _syncdata_rows(path, provider))


def _import_syncdata(
    path: Path, conn: sqlite3.Connection, provider: str
) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _syncdata_rows(path, provider),
        conn,
        namespace=provider,
        lineage=f"{provider}-native",
        native_id=_SYNCDATA_VALIDATORS[provider],
        weight=85,
    )


def import_aniyan(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from _import_syncdata(path, conn, "aniyan")


def import_anidream(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from _import_syncdata(path, conn, "anidream")


def import_aninexus(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from _import_syncdata(path, conn, "aninexus")
