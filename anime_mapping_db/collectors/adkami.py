"""adkami native catalogue."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path


from anime_mapping_db.database import MappingRecord
from anime_mapping_db.native_ids import enrich_native_ids


from anime_mapping_db.collectors._native_common import _external, _write, _read


def adkami_id(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[1-9]\d*-[1-9]\d*-1", value, re.ASCII):
        return value
    return None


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


def import_adkami(path: Path, conn: sqlite3.Connection) -> Iterator[MappingRecord]:
    yield from enrich_native_ids(
        _read(path),
        conn,
        namespace="adkami_season",
        lineage="adkami-native",
        native_id=adkami_id,
        weight=85,
    )
