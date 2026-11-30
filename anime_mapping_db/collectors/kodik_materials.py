"""Authorized Kodik material and translation metadata, never title equivalence."""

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
from anime_mapping_db.reporting.kodik_audit import next_cursor, project
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

URL = "https://kodik-api.com/list"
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
            payload = paced.post(URL, data=form).json()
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
    if url != URL or os.environ.get("MAPPINGS_KODIK_PERMISSION_CONFIRMED") != "1":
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
