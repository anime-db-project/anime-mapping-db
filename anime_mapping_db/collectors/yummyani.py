"""Permission-gated metadata-only collector for YummyAnime's documented API."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta, timezone, datetime
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.collectors.malsync_native import slug_id
from anime_mapping_db.native_ids import enrich_native_ids, positive_id
from anime_mapping_db.title_names import project_names

_PAGE_SIZE = 100
_URL = "https://api.yani.tv/anime"


def _external_id(value: object) -> str | None:
    if value is None or (type(value) in (int, str) and value in (0, "0", "")):
        return None
    result = positive_id(value)
    if result is None:
        raise ValueError("Invalid YummyAnime external ID")
    return result


def fetch_catalog(
    client: httpx.Client,
    url: str,
    *,
    max_pages: int | None = None,
    previous: list[dict] | None = None,
    detail_limit: int = 0,
) -> list[dict]:
    paced = PacedClient(client, load_policy("yummyani"))
    rows = []
    last_id = 0
    slugs = set()
    pages = 0
    while True:
        payload = paced.get(
            url,
            params={
                "sort": "id",
                "sort_forward": "true",
                "limit": _PAGE_SIZE,
                "offset": len(rows),
            },
        ).json()
        if (
            not isinstance(payload, dict)
            or "error" in payload
            or not isinstance(payload.get("response"), list)
            or len(payload["response"]) > _PAGE_SIZE
        ):
            raise ValueError("Invalid YummyAnime response")
        items = payload["response"]
        if not items:
            break
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Invalid YummyAnime row")
            native = positive_id(item.get("anime_id"))
            slug = slug_id(item.get("anime_url"))
            if native is None or int(native) <= last_id:
                raise ValueError("YummyAnime catalogue order did not advance")
            if slug is None or slug in slugs:
                logging.warning(
                    "YummyAnime missing or reused slug for numeric ID %s", native
                )
                slug = None
            remote = item.get("remote_ids")
            if not isinstance(remote, dict):
                raise ValueError("YummyAnime remote_ids projection missing")
            row = {
                "id": native,
                "slug": slug,
                "mal": _external_id(remote.get("myanimelist_id")),
                "shikimori": _external_id(remote.get("shikimori_id")),
            }
            names = project_names(
                item,
                (
                    ("title", "und", "primary"),
                    ("original", "und", "original"),
                    ("other_titles", "und", "alias"),
                ),
            )
            if names:
                row["title_names"] = names
            rows.append(row)
            last_id = int(native)
            if slug:
                slugs.add(slug)
        pages += 1
        if max_pages is not None and pages >= max_pages:
            break
    if not rows or not any(row["mal"] or row["shikimori"] for row in rows):
        raise ValueError("YummyAnime returned no usable external IDs")
    if detail_limit:
        enrich_titles(paced, url, rows, previous or [], detail_limit)
    logging.info(
        "YummyAnime catalogue: %d titles, %d requests", len(rows), paced.requests
    )
    return rows


def enrich_titles(
    paced: PacedClient, url: str, rows: list[dict], previous: list[dict], limit: int
) -> None:
    today = datetime.now(timezone.utc).date()
    cutoff = (today - timedelta(days=30)).isoformat()
    old = {(row["id"], row["slug"]): row for row in previous}
    for row in rows:
        prior = old.get((row["id"], row["slug"]), {})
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
            if name.get("field") in ("detail.original", "detail.other_titles")
        )
    pending = sorted(
        (
            row
            for row in rows
            if row.get("slug") and row.get("details_checked", "") < cutoff
        ),
        key=lambda row: (row.get("details_checked", ""), int(row["id"])),
    )
    budget = min(max(0, limit), max(0, paced.policy.max_requests - paced.requests - 1))
    for row in pending[:budget]:
        payload = paced.get(url.rstrip("/") + "/" + row["id"]).json()
        item = payload.get("response")
        if (
            not isinstance(item, dict)
            or positive_id(item.get("anime_id")) != row["id"]
            or slug_id(item.get("anime_url")) != row["slug"]
        ):
            raise ValueError("YummyAnime detail identity mismatch")
        if "original" not in item and "other_titles" not in item:
            raise ValueError("YummyAnime detail name projection missing")
        names = project_names(
            item,
            (("original", "und", "original"), ("other_titles", "und", "alias")),
        )
        row["title_names"] = [
            name
            for name in row.get("title_names", [])
            if not name["field"].startswith("detail.")
        ]
        for name in names:
            name["field"] = "detail." + name["field"]
            row["title_names"].append(name)
        row["details_checked"] = today.isoformat()
    logging.info(
        "YummyAnime details checked: %d/%d",
        sum("details_checked" in row for row in rows),
        len(rows),
    )


def download_yummyani(
    url: str, target: Path, *, timeout: float, previous_path: Path | None = None
) -> None:
    token = os.environ.get("MAPPINGS_YUMMYANI_APPLICATION_TOKEN", "").strip()
    if not token:
        raise ValueError("YummyAnime requires an authorized application token")
    if url != _URL:
        raise ValueError("Unexpected YummyAnime API URL")
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent(),
            "X-Application": token,
        },
    ) as client:
        previous = (
            json.loads(previous_path.read_text(encoding="utf-8"))
            if previous_path is not None
            else []
        )
        limit = int(os.environ.get("MAPPINGS_YUMMYANI_DETAIL_LIMIT") or "100")
        rows = fetch_catalog(client, url, previous=previous, detail_limit=limit)
    target.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")


def import_yummyani(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty YummyAnime snapshot")
    numeric = list(
        enrich_native_ids(
            rows, conn, namespace="yummyani_id", lineage="yummyani-native", weight=85
        )
    )
    # Only expose the MALSync-compatible slug for numeric identities accepted
    # in this same snapshot. Both identifiers share the same evidence lineage.
    accepted = {record.ids["yummyani_id"][0] for record in numeric}
    yield from numeric
    yield from enrich_native_ids(
        (
            {**row, "id": row["slug"]}
            for row in rows
            if row["id"] in accepted and row.get("slug")
        ),
        conn,
        namespace="yummyani",
        lineage="yummyani-native",
        native_id=slug_id,
        weight=85,
    )
