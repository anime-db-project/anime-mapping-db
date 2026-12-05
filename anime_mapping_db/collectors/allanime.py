"""AllAnime native GraphQL title references; no playback data."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids, positive_id
from anime_mapping_db.title_names import project_names

URL = "https://api.allanime.day/api"
PAGE_SIZE = 50
_QUERY = """
query($search: SearchInput, $limit: Int, $page: Int,
      $translationType: VaildTranslationTypeEnumType,
      $countryOrigin: VaildCountryOriginEnumType) {
  shows(search: $search, limit: $limit, page: $page,
        translationType: $translationType, countryOrigin: $countryOrigin) {
    edges { _id name malId aniListId }
    pageInfo { total }
  }
}
"""


def native_id(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value):
        if not value.isdecimal():
            return value
    return None


def _anchor(value: object) -> str | None:
    if (
        value is None
        or value == ""
        or (type(value) in (str, int) and value in (0, "0"))
    ):
        return None
    result = positive_id(value)
    if result is None:
        raise ValueError("Invalid AllAnime external ID")
    return result


def fetch_catalogue(client: httpx.Client) -> list[dict]:
    paced = PacedClient(client, load_policy("allanime"))
    rows = []
    seen = set()
    total = None
    page = 1
    rechecked = False
    while True:
        payload = paced.post(
            URL,
            json={
                "query": _QUERY,
                "variables": {
                    "search": {"allowAdult": False, "allowUnknown": False},
                    "limit": PAGE_SIZE,
                    "page": page,
                    "translationType": "sub",
                    "countryOrigin": "ALL",
                },
            },
        ).json()
        if not isinstance(payload, dict) or payload.get("errors"):
            raise ValueError("AllAnime GraphQL request failed")
        shows = payload["data"]["shows"]
        count = shows["pageInfo"]["total"]
        items = shows["edges"]
        if (
            type(count) is not int
            or not 1 <= count <= 100_000
            or (total is not None and abs(total - count) > max(1, total // 100))
            or not isinstance(items, list)
            or len(items) != min(PAGE_SIZE, max(0, count - (page - 1) * PAGE_SIZE))
        ):
            # A changing catalogue can expose an inconsistent boundary once.
            # Recheck the same page, never accept a contradictory result.
            if not rechecked and paced.requests < paced.policy.max_requests:
                rechecked = True
                logging.warning("Rechecking inconsistent AllAnime page %d", page)
                continue
            size = len(items) if isinstance(items, list) else "invalid"
            raise ValueError(
                f"Incomplete or changed AllAnime pagination: page={page}, "
                f"previous_total={total}, advertised_total={count}, rows={size}"
            )
        if count < len(rows):
            raise ValueError("AllAnime total smaller than verified rows")
        if (count + PAGE_SIZE - 1) // PAGE_SIZE > paced.policy.max_requests:
            raise ValueError(
                "AllAnime catalogue exceeds the permitted per-run request budget"
            )
        if total is not None and count != total:
            logging.info(
                "AllAnime catalogue changed during collection: %d -> %d", total, count
            )
        total = count
        rechecked = False
        for item in items:
            native = native_id(item["_id"])
            if native is None or native in seen:
                raise ValueError("Invalid or duplicate AllAnime title ID")
            seen.add(native)
            rows.append(
                {
                    "id": native,
                    "mal": _anchor(item["malId"]),
                    "anilist": _anchor(item["aniListId"]),
                    **(
                        {
                            "title_names": project_names(
                                item, (("name", "und", "primary"),)
                            )
                        }
                        if item.get("name")
                        else {}
                    ),
                }
            )
        if len(rows) == total:
            break
        page += 1
    if not any(row["mal"] or row["anilist"] for row in rows):
        raise ValueError("AllAnime catalogue has no external references")
    return sorted(rows, key=lambda row: row["id"])


def download_allanime(url: str, target: Path, *, timeout: float) -> None:
    if url != URL:
        raise ValueError("Unexpected AllAnime endpoint")
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={"Accept": "application/json", "User-Agent": user_agent()},
    ) as client:
        rows = fetch_catalogue(client)
    target.write_text(
        json.dumps(rows, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )


def import_allanime(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty AllAnime snapshot")
    seen = set()
    for row in rows:
        native = native_id(row["id"])
        if native is None or native in seen:
            raise ValueError("Invalid or duplicate AllAnime snapshot ID")
        seen.add(native)
        _anchor(row["mal"])
        _anchor(row["anilist"])
    yield from enrich_native_ids(
        rows, conn, namespace="allanime", lineage="allanime-native", native_id=native_id
    )
