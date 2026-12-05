"""Generic title catalogue orchestration and persistence source catalogue and metadata projection."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    user_agent,
)
from anime_mapping_db.native_ids import enrich_native_ids
from anime_mapping_db.title_urls import parse_card_id

from anime_mapping_db.config.title_catalogue_specs import CATALOGUES

from anime_mapping_db.collectors._title_common import (
    CROSSREFS,
    _id,
    validate_catalogue,
    language_tag as language_tag,
)
from anime_mapping_db.collectors.registry import TITLE_COLLECTORS
from anime_mapping_db.collectors.candidate_catalogues import NEW_IMPORTERS
from anime_mapping_db.collectors.telegram_catalogues import TELEGRAM_IMPORTERS
from anime_mapping_db.title_names import NATIVE_SOURCES
from anime_mapping_db.catalogue_quality import admitted_rows, previous_scope_filter
from anime_mapping_db.collectors.mal import project_mal as project_mal
from anime_mapping_db.collectors.shikimori import project_shikimori as project_shikimori
from anime_mapping_db.collectors.anilist import project_anilist as project_anilist
from anime_mapping_db.collectors.kitsu import project_kitsu as project_kitsu
from anime_mapping_db.collectors.anisearch import project_anisearch as project_anisearch
from anime_mapping_db.collectors.anisearch import fetch_anisearch as fetch_anisearch
from anime_mapping_db.collectors.wikidata import project_wikidata as project_wikidata
from anime_mapping_db.collectors.wikidata import wikidata_entities as wikidata_entities
from anime_mapping_db.collectors.wikidata import fetch_wikidata as fetch_wikidata
from anime_mapping_db.collectors.anidb import parse_anidb as parse_anidb
from anime_mapping_db.collectors.imdb import parse_imdb as parse_imdb
from anime_mapping_db.collectors.bangumi import project_bangumi as project_bangumi
from anime_mapping_db.collectors.bangumi import fetch_bangumi as fetch_bangumi
from anime_mapping_db.collectors.animethemes import (
    project_animethemes as project_animethemes,
)
from anime_mapping_db.collectors.hikka import project_hikka as project_hikka
from anime_mapping_db.collectors.simkl import project_simkl as project_simkl
from anime_mapping_db.collectors.tmdb import project_tmdb as project_tmdb
from anime_mapping_db.collectors.soruly_chinese import (
    project_soruly_chinese as project_soruly_chinese,
)


def fetch_api(client, importer, *, max_pages=None):
    return TITLE_COLLECTORS[importer].fetch_titles(
        client, CATALOGUES[importer][1], max_pages=max_pages
    )


def fetch_new_paginated(client, importer, previous):
    return TITLE_COLLECTORS[importer].fetch_titles(
        client, CATALOGUES[importer][1], previous
    )


def fetch_seeded_titles(client, importer, previous):
    return TITLE_COLLECTORS[importer].fetch_titles(
        client, CATALOGUES[importer][1], previous
    )


def download_catalogue(
    importer: str,
    url: str,
    target: Path,
    *,
    timeout: float,
    previous_path: Path | None = None,
) -> None:
    provider, expected, _mode = CATALOGUES[importer]
    source = (
        "ANILIBERTY_FRANCHISES"
        if importer == "titles_aniliberty_franchises"
        else "SORULY_CHINESE"
        if importer == "titles_soruly_chinese"
        else "BSTO"
        if importer == "titles_bsto"
        else "ONWAVE_TELEGRAM"
        if importer == "titles_onwave_telegram"
        else "DUBLYAZHNAYA"
        if importer == "titles_dublyazhnaya"
        else "DUBLYAZHNAYA_TELEGRAM"
        if importer == "titles_dublyazhnaya_telegram"
        else "FRANIME"
        if importer == "titles_franime"
        else provider.upper()
    )
    if url != expected or (
        provider != "wikidata"
        and os.environ.get(f"MAPPINGS_{source}_TITLES_PERMISSION_CONFIRMED") != "1"
    ):
        raise ValueError(
            "Direct title catalogue requires confirmed collection and distribution permission"
        )
    headers = {"User-Agent": user_agent(), "Accept": "application/json"}
    collector = TITLE_COLLECTORS[importer]
    if configure := getattr(collector, "configure_headers", None):
        configure(headers)
    prior = (
        validate_catalogue(json.loads(previous_path.read_text("utf-8")))
        if previous_path
        else None
    )
    from anime_mapping_db.pipeline.collection_failures import (
        PartialCatalogue,
        INCREMENTAL_PARTIAL_IMPORTERS,
    )

    interrupted = None
    with httpx.Client(
        timeout=timeout, follow_redirects=False, headers=headers
    ) as client:
        try:
            rows = collector.fetch_titles(client, url, prior, target)
        except PartialCatalogue as exc:
            if importer not in INCREMENTAL_PARTIAL_IMPORTERS:
                raise
            interrupted = exc
            rows = exc.rows
    rows = validate_catalogue(rows)
    target.write_text(
        json.dumps(
            sorted(rows, key=lambda row: row["id"]),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    if interrupted is not None:
        raise interrupted


def import_catalogue(importer: str, path: Path, conn: sqlite3.Connection):
    provider = CATALOGUES[importer][0]
    rows = validate_catalogue(json.loads(path.read_text("utf-8")))
    if (
        importer in NEW_IMPORTERS
        or importer in TELEGRAM_IMPORTERS
        or importer
        in {
            "titles_soruly_chinese",
            "titles_animego",
            "titles_onwave",
            "titles_animevost",
            "titles_bsto",
        }
    ):
        return
    if provider in (
        "shikimori",
        "anilist",
        "kitsu",
        "anisearch",
        "hikka",
        "animethemes",
        "simkl",
    ):
        anchors = tuple(
            key
            for key in ("mal", "shikimori", "anilist", "anidb", "kitsu")
            if key != provider
        )
        yield from enrich_native_ids(
            rows,
            conn,
            namespace=provider,
            lineage=importer,
            anchor_providers=anchors,
            native_id=lambda value: _id(provider, value),
        )


def create_catalogue_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS title_catalogue_ids (
            provider TEXT NOT NULL, external_id TEXT NOT NULL, dataset TEXT NOT NULL,
            PRIMARY KEY(provider, external_id, dataset)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS title_catalogue_references (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            target_provider TEXT NOT NULL, target_id TEXT NOT NULL,
            relation_scope TEXT NOT NULL, dataset TEXT NOT NULL,
            PRIMARY KEY(provider, external_id, target_provider, target_id, dataset)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS title_catalogue_references_reverse
            ON title_catalogue_references(target_provider, target_id);
        CREATE VIEW IF NOT EXISTS title_languages AS
            SELECT DISTINCT language FROM title_names;
        CREATE VIEW IF NOT EXISTS title_source_languages AS
            SELECT dataset, provider, language, COUNT(*) AS names,
                COUNT(DISTINCT external_id) AS titles
            FROM title_names GROUP BY dataset, provider, language;
    """)


def write_catalogue(
    conn: sqlite3.Connection,
    importer: str,
    dataset: str,
    path: Path | None,
    previous_db: Path | None = None,
) -> None:
    if importer not in NATIVE_SOURCES:
        return
    if path is None:
        if previous_db is not None and previous_db.is_file():
            with closing(
                sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
            ) as prior:
                for table in (
                    "title_catalogue_ids",
                    "title_catalogue_references",
                    *(
                        ("identifier_aliases",)
                        if getattr(
                            TITLE_COLLECTORS.get(importer), "write_aliases", None
                        )
                        else ()
                    ),
                ):
                    if prior.execute(
                        "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name=?",
                        (table,),
                    ).fetchone():
                        cols = 3 if table == "title_catalogue_ids" else 6
                        quality, params = previous_scope_filter(importer, prior)
                        conn.executemany(
                            f"INSERT OR IGNORE INTO {table} VALUES ({','.join('?' for _ in range(cols))})",
                            prior.execute(
                                f"SELECT * FROM {table} WHERE dataset=?" + quality,
                                (dataset, dataset, *params) if params else (dataset,),
                            ),
                        )
        return
    provider = NATIVE_SOURCES[importer]
    rows = json.loads(path.read_text("utf-8"))
    if importer in CATALOGUES:
        rows = validate_catalogue(rows)
    if not isinstance(rows, list):
        raise ValueError("Invalid native catalogue")
    rows = list(admitted_rows(importer, rows))
    conn.executemany(
        "INSERT OR IGNORE INTO title_catalogue_ids VALUES (?, ?, ?)",
        ((provider, str(row["id"]), dataset) for row in rows),
    )

    collector = TITLE_COLLECTORS.get(importer)
    if write_aliases := getattr(collector, "write_aliases", None):
        write_aliases(conn, rows, dataset)

    scope_fn = getattr(collector, "reference_scope", None)

    def references():
        for row in rows:
            raw_refs = row.get("external_references", {})
            for key, scope in CROSSREFS.items():
                if key == provider:
                    continue
                values = raw_refs.get(key, [])
                if row.get(key):
                    values = [*values, row[key]]
                for raw in values:
                    if value := _id(key, raw):
                        yield (
                            provider,
                            str(row["id"]),
                            key,
                            value,
                            scope_fn(row, key, value, scope) if scope_fn else scope,
                            dataset,
                        )

    conn.executemany(
        "INSERT OR IGNORE INTO title_catalogue_references VALUES (?, ?, ?, ?, ?, ?)",
        references(),
    )
