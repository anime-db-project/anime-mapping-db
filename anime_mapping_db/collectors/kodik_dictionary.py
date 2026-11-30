"""Authorized Kodik translation directory, independent of material pagination."""

from __future__ import annotations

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

URL = "https://kodik-api.com/translations/v2"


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
            URL, data={"token": token, "types": "anime,anime-serial"}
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
    if url != URL or os.environ.get("MAPPINGS_KODIK_PERMISSION_CONFIRMED") != "1":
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
