"""Source-attributed title names; never evidence of identifier equivalence."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata

from anime_mapping_db.title_catalogue_specs import CATALOGUES
from contextlib import closing
from pathlib import Path

# A title in Latin script alone cannot establish English versus Japanese romaji.
# Explicit language annotations can be added independently of the table schema.
LANGUAGE_TAG = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?")

# AOD already includes names in its existing downloadable JSONL snapshot.
# Native API collectors project only name fields alongside their IDs.
NATIVE_SOURCES = {
    **{key: value[0] for key, value in CATALOGUES.items()},
    "animeon": "animeon",
    "allanime": "allanime",
    "kodik_materials": "kodik",
    "annict_api": "annict",
    "anime365": "anime365",
    "aniliberty": "aniliberty",
    "docchi": "docchi",
    "animelib": "animelib",
    "yummyani": "yummyani_id",
}


def clean_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > 1000 or any(ord(char) < 32 for char in value):
        return None
    return value


def name_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def project_names(item: dict, fields: tuple[tuple[str, str, str], ...]) -> list[dict]:
    rows = []
    for field, language, kind in fields:
        values = item.get(field)
        if not isinstance(values, list):
            values = [values]
        for value in values:
            name = clean_name(value)
            if name is not None:
                rows.append(
                    {"name": name, "language": language, "kind": kind, "field": field}
                )
    return rows


def create_title_names(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS title_names (
            provider TEXT NOT NULL,
            external_id TEXT NOT NULL,
            language TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('primary', 'original', 'alias')),
            name TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            dataset TEXT NOT NULL,
            source_field TEXT NOT NULL,
            PRIMARY KEY(provider, external_id, language, kind, name, dataset, source_field)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS title_names_search
            ON title_names(normalized_name, language, provider, external_id);
    """)


def _claims(importer: str, path: Path):
    if importer == "manami":
        from anime_mapping_db.importers.direct import _ids_from_source_urls

        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                item = json.loads(line)
                if not isinstance(item, dict) or not isinstance(
                    item.get("sources"), list
                ):
                    continue
                ids = _ids_from_source_urls(item["sources"])
                # Attach to a single explicitly supplied title anchor, not a
                # guessed identity or all potentially conflicting upstream IDs.
                for provider in ("mal", "anilist", "anidb", "kitsu"):
                    values = ids.get(provider, ())
                    if len(values) == 1:
                        names = project_names(
                            item,
                            (("title", "und", "primary"), ("synonyms", "und", "alias")),
                        )
                        yield provider, values[0], names
                        break
        return
    provider = NATIVE_SOURCES[importer]
    for row in json.loads(path.read_text(encoding="utf-8")):
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            yield provider, row["id"], row.get("title_names", [])


def write_title_names(
    conn: sqlite3.Connection,
    importer: str,
    dataset: str,
    path: Path | None,
    previous_db: Path | None = None,
) -> None:
    if importer not in NATIVE_SOURCES and importer != "manami":
        return
    if path is None:
        if previous_db is None or not previous_db.is_file():
            return
        with closing(
            sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as prior:
            if prior.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type='table'"
            ).fetchone():
                conn.executemany(
                    "INSERT OR IGNORE INTO title_names VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    prior.execute(
                        "SELECT * FROM title_names WHERE dataset=?", (dataset,)
                    ),
                )
        return

    def rows():
        for provider, external, names in _claims(importer, path):
            if not isinstance(names, list):
                continue
            for claim in names:
                if not isinstance(claim, dict):
                    continue
                name = clean_name(claim.get("name"))
                language = claim.get("language")
                kind = claim.get("kind")
                field = claim.get("field")
                if (
                    name is None
                    or not isinstance(language, str)
                    or not LANGUAGE_TAG.fullmatch(language)
                    or kind not in ("primary", "original", "alias")
                    or not isinstance(field, str)
                    or not 1 <= len(field) <= 100
                ):
                    continue
                yield (
                    provider,
                    str(external),
                    language,
                    kind,
                    name,
                    name_key(name),
                    dataset,
                    field,
                )

    conn.executemany(
        "INSERT OR IGNORE INTO title_names VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows()
    )


class TitleNameResolver:
    """Read direct name claims without merging titles on textual similarity."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def names(self, provider: str, external_id: str) -> list[dict]:
        if not self.path.is_file():
            return []
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type='table'"
            ).fetchone():
                return []
            conn.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in conn.execute(
                    "SELECT language, kind, name, dataset, source_field FROM title_names "
                    "WHERE provider=? AND external_id=? ORDER BY language, kind, name, dataset",
                    (provider, external_id),
                )
            ]

    def names_for_amdb(self, anchor: int | str) -> list[dict]:
        """Names from already accepted group members; never merge by title text."""
        from anime_mapping_db.anchors import AnchorResolver

        members = AnchorResolver(self.path).ids_for(anchor)
        if not members:
            return []
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type='table'"
            ).fetchone():
                return []
            conn.row_factory = sqlite3.Row
            result = []
            for provider, values in sorted(members.items()):
                for external in values:
                    result.extend(
                        dict(row)
                        for row in conn.execute(
                            "SELECT provider, external_id, language, kind, name, "
                            "dataset, source_field FROM title_names "
                            "WHERE provider=? AND external_id=? "
                            "ORDER BY language, kind, name, dataset, source_field",
                            (provider, external),
                        )
                    )
            return result

    def search(
        self, name: str, *, language: str | None = None, limit: int = 50
    ) -> list[dict]:
        if not 1 <= limit <= 1000:
            raise ValueError("Invalid title search limit")
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type='table'"
            ).fetchone():
                return []
            conn.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in conn.execute(
                    "SELECT DISTINCT provider, external_id, language, name FROM title_names "
                    "WHERE normalized_name=? AND (? IS NULL OR language=?) "
                    "ORDER BY provider, external_id, language, name LIMIT ?",
                    (name_key(name), language, language, limit),
                )
            ]
