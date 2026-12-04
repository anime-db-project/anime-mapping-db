"""docchi native catalogue."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids
from anime_mapping_db.title_names import project_names


from anime_mapping_db.collectors._native_common import (
    slug_id,
    _external,
    _read,
    _download,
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


def download_docchi(url: str, target: Path, *, timeout: float) -> None:
    _download(url, target, timeout, fetch_docchi)


def import_docchi(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _read(path),
        conn,
        namespace="docchi",
        lineage="docchi-native",
        native_id=slug_id,
        weight=85,
    )
