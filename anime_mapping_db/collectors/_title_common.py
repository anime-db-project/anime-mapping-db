"""Shared source catalogue and metadata projection."""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx

from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import (
    LANGUAGE_TAG,
)

CROSSREFS = {
    "bsto_season": "season_reference",
    "franime_series": "series_reference",
    "franime_observed_id": "unverified_title_scope",
    "tsukuyomi_observed_id": "unverified_title_scope",
    "dublyazhnaya_telegram_message": "episode_reference",
    "mal": "title_reference",
    "shikimori": "title_reference",
    "anilist": "title_reference",
    "anidb": "title_reference",
    "kitsu": "title_reference",
    "imdb": "series_or_title",
    "tvdb": "series_or_title",
    "kinopoisk": "series_or_title",
    "worldart": "unverified_title_scope",
    "tmdb": "unverified_title_scope",
    "alloha": "unverified_title_scope",
    "sovetromantica": "title_reference",
    "anidub": "title_reference",
    "aniliberty_slug": "slug_reference",
    "tvdb_season": "season_reference",
    "tmdb_movie": "movie_reference",
    "tmdb_tv": "series_reference",
    "crunchyroll_series": "series_reference",
    "crunchyroll_season": "season_reference",
    "kodik_translation": "translation",
    "animethemes_slug": "slug_reference",
    "bangumi": "title_reference",
    "ann": "title_reference",
    "animeplanet": "title_reference",
}


def language_tag(value: object) -> str:
    if not isinstance(value, str):
        return "und"
    parts = value.replace("_", "-").split("-")
    tag = "-".join(
        [parts[0].lower()]
        + [part.title() if len(part) == 4 else part.upper() for part in parts[1:]]
    )
    if value.lower() in ("en_jp", "en-jp"):
        return "ja-Latn"
    # AniDB marks transliterations with x-<language>t.
    transliteration = re.fullmatch(r"x-([a-z]{2,3})t", value.lower())
    if transliteration:
        return transliteration[1] + "-Latn"
    return tag if LANGUAGE_TAG.fullmatch(tag) else "und"


def _id(provider: str, value: object) -> str | None:
    if provider == "dublyazhnaya_telegram_message":
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"[1-9]\d*:[1-9]\d*", value)
            else None
        )
    if provider == "franime_series":
        return (
            value
            if isinstance(value, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,240}", value)
            else None
        )
    if provider in {"bsto_series", "bsto_season"}:
        pattern = r"[A-Za-z0-9][A-Za-z0-9_-]{0,240}" + (
            r"\?s=[1-9][0-9]*" if provider == "bsto_season" else ""
        )
        return (
            value if isinstance(value, str) and re.fullmatch(pattern, value) else None
        )
    if provider == "wikidata":
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"Q[1-9][0-9]*", value)
            else None
        )
    if provider in {
        "hikka",
        "animethemes_slug",
        "animeplanet",
        "aniliberty_slug",
        "crunchyroll_series",
        "crunchyroll_season",
        "tvdb_season",
    }:
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_:-]{1,256}", value)
            else None
        )
    if provider == "imdb":
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"tt[0-9]+", value)
            else None
        )
    return positive_id(value)


def _row(
    provider: str, value: object, names: list[dict], refs: dict | None = None
) -> dict:
    native = _id(provider, value)
    if native is None:
        raise ValueError(f"Invalid {provider} catalogue identity")
    row = {"id": native, "title_names": names}
    for target, raw in (refs or {}).items():
        if target != provider and target in CROSSREFS:
            ref = _id(target, raw)
            if ref:
                row[target] = ref
    return row


def validate_catalogue(rows: object) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty title catalogue")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError("Invalid title catalogue identity")
        if row["id"] in seen or not isinstance(row.get("title_names"), list):
            raise ValueError("Duplicate title ID or invalid name projection")
        seen.add(row["id"])
    return rows


def _add(rows: dict, row: dict) -> None:
    if row["id"] in rows:
        raise ValueError("Duplicate title ID during catalogue pagination")
    rows[row["id"]] = row


def known_ids(provider: str) -> set[str]:
    path = Path(os.environ.get("MAPPINGS_KNOWN_IDS_DB", "data/mappings/mappings.db"))
    if not path.is_file():
        raise ValueError("A validated previous mapping database is required as ID seed")
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        return {
            value
            for (value,) in conn.execute(
                "SELECT external_id FROM nodes WHERE provider=?", (provider,)
            )
            if _id(provider, value)
        }


def _download_dump(client: httpx.Client, url: str, path: Path) -> None:
    from anime_mapping_db.pipeline.http_validators import request_headers, observe

    with client.stream("GET", url, headers=request_headers(url)) as response:
        observe(url, response)
        response.raise_for_status()
        with path.open("wb") as handle:
            size = 0
            for chunk in response.iter_bytes(1024 * 1024):
                size += len(chunk)
                if size > 3 * 1024**3:
                    raise ValueError("Title dump exceeds compressed size budget")
                handle.write(chunk)
