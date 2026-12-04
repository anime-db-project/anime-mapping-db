"""Shared native snapshot validation and transport."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    user_agent,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids, positive_id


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


def _read(path: Path) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(rows, list)
        or not rows
        or not all(isinstance(row, dict) for row in rows)
    ):
        raise ValueError("Invalid native ID snapshot")
    return rows


def _syncdata_rows(path: Path, provider: str, validate) -> list[dict]:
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


def normalize_syncdata(path: Path, provider: str, validate) -> None:
    _write(path, _syncdata_rows(path, provider, validate))


def _import_syncdata(
    path: Path, conn: sqlite3.Connection, provider: str, validate
) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _syncdata_rows(path, provider, validate),
        conn,
        namespace=provider,
        lineage=f"{provider}-native",
        native_id=validate,
        weight=85,
    )
