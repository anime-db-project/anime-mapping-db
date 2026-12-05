"""Source-attributed title names; never evidence of identifier equivalence."""

from __future__ import annotations

import csv
import json
from xml.etree.ElementTree import iterparse
import sqlite3
import unicodedata

from anime_mapping_db.config.title_catalogue_specs import CATALOGUES
from contextlib import closing
from pathlib import Path

from anime_mapping_db.storage.read_session import ReadSessionMixin

# Retain the public regex export used by collectors and older integrations.
from anime_mapping_db.config.title_languages import LANGUAGE_TAG as LANGUAGE_TAG
from anime_mapping_db.config.title_languages import canonical_language
from anime_mapping_db.language_inference import MARKER, original_claim
from anime_mapping_db.catalogue_quality import admitted_rows, previous_scope_filter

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
    **{
        key: key
        for key in (
            "aniyan",
            "anidream",
            "aninexus",
            "animepahe",
            "animeunity",
            "animeonsen",
            "animewho",
            "hinatasoul",
            "witanime",
            "miruro",
            "tioanime",
        )
    },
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


DUMP_NAME_SOURCES = {
    "athanasso",
    "animap_id",
    "animeapi",
    "anitrakt_tv",
    "anitrakt_movie",
    "anime_and_manga_lists",
    "anime_lists",
}


def _dump_claims(importer: str, path: Path):
    import ijson

    if importer in {"athanasso", "animap_id"}:
        with path.open("rb") as handle:
            for row in ijson.items(handle, "data.item"):
                for provider in ("mal", "anilist", "anidb", "kitsu"):
                    ids = row.get(provider, [])
                    if len(ids) == 1:
                        yield provider, ids[0], row.get("title_names", [])
                        break
    elif importer == "animeapi":
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                for field, provider in (
                    ("myanimelist", "mal"),
                    ("anilist", "anilist"),
                    ("anidb", "anidb"),
                ):
                    value = str(row.get(field) or "").strip()
                    if (
                        value.isascii()
                        and value.isdecimal()
                        and not value.startswith("0")
                    ):
                        yield (
                            provider,
                            value,
                            project_names(row, (("title", "und", "primary"),)),
                        )
                        break
    elif importer == "anime_lists":
        for _, item in iterparse(path, events=("end",)):
            if item.tag.rsplit("}", 1)[-1] == "anime":
                value = item.get("anidbid", "")
                if value.isdecimal():
                    yield (
                        "anidb",
                        value,
                        project_names(
                            {"name": item.findtext("name")},
                            (("name", "und", "primary"),),
                        ),
                    )
                item.clear()
    else:
        with path.open("rb") as handle:
            for row in ijson.items(handle, "item"):
                if importer == "anime_and_manga_lists":
                    value = row.get("idAL")
                    if value:
                        names = project_names(
                            row.get("titles") or {},
                            (
                                ("romaji", "und", "primary"),
                                ("english", "en", "primary"),
                                ("native", "und", "original"),
                            ),
                        )
                        yield "anilist", str(value), names
                else:
                    for key, provider in (("myanimelist", "mal"), ("trakt", "trakt")):
                        value = row.get(key) or {}
                        if value.get("id"):
                            yield (
                                provider,
                                str(value["id"]),
                                project_names(value, (("title", "und", "primary"),)),
                            )


def _claims(importer: str, path: Path):
    if importer in DUMP_NAME_SOURCES:
        yield from _dump_claims(importer, path)
        return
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
    for row in admitted_rows(importer, json.loads(path.read_text(encoding="utf-8"))):
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            yield provider, row["id"], row.get("title_names", [])


def write_title_names(
    conn: sqlite3.Connection,
    importer: str,
    dataset: str,
    path: Path | None,
    previous_db: Path | None = None,
) -> None:
    if (
        importer not in NATIVE_SOURCES
        and importer != "manami"
        and importer not in DUMP_NAME_SOURCES
    ):
        return
    if path is None:
        if previous_db is None or not previous_db.is_file():
            return
        with closing(
            sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as prior:
            if prior.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type IN ('table','view')"
            ).fetchone():
                quality, params = previous_scope_filter(importer, prior)
                conn.executemany(
                    "INSERT OR IGNORE INTO title_names VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        (
                            provider,
                            external,
                            canonical_language(
                                original_claim(language, field)[0], importer=importer
                            ),
                            kind,
                            name,
                            normalized,
                            source,
                            original_claim(language, field)[1],
                        )
                        for provider, external, language, kind, name, normalized, source, field in prior.execute(
                            "SELECT * FROM title_names WHERE dataset=?" + quality,
                            (dataset, dataset, *params) if params else (dataset,),
                        )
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
                language = canonical_language(claim.get("language"), importer=importer)
                kind = claim.get("kind")
                field = claim.get("field")
                if (
                    name is None
                    or kind not in ("primary", "original", "alias")
                    or not isinstance(field, str)
                    or not 1 <= len(field) <= 100
                    or MARKER in field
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


class TitleNameResolver(ReadSessionMixin):
    """Read direct name claims without merging titles on textual similarity."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def names(self, provider: str, external_id: str) -> list[dict]:
        if not self.path.is_file():
            return []
        with self._read_connection() as conn:
            conn.row_factory = sqlite3.Row
            try:
                return [
                    dict(row)
                    for row in conn.execute(
                        "SELECT language, kind, name, dataset, source_field FROM title_names "
                        "WHERE provider=? AND external_id=? "
                        "ORDER BY language, kind, name, dataset, source_field",
                        (provider, external_id),
                    )
                ]
            except sqlite3.OperationalError as exc:
                if str(exc) == "no such table: title_names":
                    return []
                raise

    def names_for_amdb(self, anchor: int | str) -> list[dict]:
        """Names from already accepted group members; never merge by title text."""
        from anime_mapping_db.anchors import AnchorResolver

        members = AnchorResolver(self.path).ids_for(anchor)
        if not members:
            return []
        with self._read_connection() as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type IN ('table','view')"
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
        with self._read_connection() as conn:
            conn.row_factory = sqlite3.Row
            key = name_key(name)
            canonical = canonical_language(language) if language is not None else None
            if language is None:
                params = (key, limit)
                condition = ""
            elif canonical == language:
                params = (key, canonical, limit)
                condition = "=?"
            else:
                params = (key, canonical, language, limit)
                condition = " IN (?,?)"
            # Search needs neither provenance nor the title kind. Skip those joins
            # for compact release databases, while retaining the staging/legacy path.
            where = "t.normalized_name=?"
            if language is not None:
                where += " AND l.tag" + condition
            for relation in ("title_names_grouped", "title_names_packed"):
                try:
                    return [
                        dict(row)
                        for row in conn.execute(
                            "SELECT DISTINCT i.provider, i.external_id, l.tag AS language, t.name "
                            "FROM metadata_text_dictionary t "
                            f"JOIN {relation} p ON p.text_id=t.id "
                            "JOIN metadata_identity_dictionary i ON i.id=p.identity_id "
                            "JOIN metadata_language_dictionary l ON l.id=p.language_id "
                            f"WHERE {where} ORDER BY i.provider, i.external_id, l.tag, t.name LIMIT ?",
                            params,
                        )
                    ]
                except sqlite3.OperationalError as exc:
                    if not str(exc).startswith("no such table: "):
                        raise
            where = "normalized_name=?"
            if language is not None:
                where += " AND language" + condition
            try:
                return [
                    dict(row)
                    for row in conn.execute(
                        "SELECT DISTINCT provider, external_id, language, name FROM title_names "
                        f"WHERE {where} ORDER BY provider, external_id, language, name LIMIT ?",
                        params,
                    )
                ]
            except sqlite3.OperationalError as exc:
                if str(exc) == "no such table: title_names":
                    return []
                raise
