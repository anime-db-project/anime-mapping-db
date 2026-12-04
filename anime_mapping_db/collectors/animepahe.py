"""animepahe title-page metadata."""

from __future__ import annotations

import re
from urllib.parse import urlsplit


from anime_mapping_db.collectors.malsync_authorized import normalize_authorized
from anime_mapping_db.collectors._native_common import slug_id
from anime_mapping_db.native_ids import positive_id


from anime_mapping_db.collectors._web_catalogue import (
    _same_origin,
    _Metadata,
    _one,
    fetch_web_catalogue as _fetch_web,
)
from anime_mapping_db.title_names import project_names

ORIGIN = "https://animepahe.com"
CARD_PATTERN = "/anime/([^/]+)/?"


def extract_title(url: str, html: str) -> dict:
    provider = "animepahe"
    origin, pattern = (ORIGIN, CARD_PATTERN)
    match = re.fullmatch(pattern, urlsplit(url).path)
    if not _same_origin(url, origin) or not match or urlsplit(url).query:
        raise ValueError("Unexpected title URL")
    native = match[1]
    page = _Metadata()
    page.feed(html)
    names = project_names(
        {"h1": [" ".join(v.split()) for v in page.headings]},
        (("h1", "und", "primary"),),
    )
    row = {"id": native, "scope": "title"}
    if names:
        row["title_names"] = names
    native = positive_id(_one(page.meta["id"]))
    if native is None:
        raise ValueError("Missing numeric animepahe title ID")
    row["id"] = native
    for anchor, names in (
        ("mal", ("mal", "myanimelist")),
        ("anilist", ("anilist",)),
        ("kitsu", ("kitsu",)),
    ):
        values = set().union(*(page.meta[name] for name in names))
        value = _one(values)
        if value is not None and positive_id(value) is None:
            raise ValueError("Invalid external meta ID")
        row[anchor] = value
    if provider != "animepahe" and (not page.h1) and (not page.who):
        if provider != "animeonsen" or not page.meta["ao-content-mal-url"]:
            raise ValueError("Title markup missing")
    if not slug_id(row["id"]):
        raise ValueError("Invalid native title ID")
    return row


def fetch_web(client, origin):
    if origin != ORIGIN:
        raise ValueError("Unexpected catalogue origin")
    return _fetch_web(
        client, "animepahe", origin, pattern=CARD_PATTERN, extract=extract_title
    )


def normalize_snapshot(path):
    normalize_authorized(path, "animepahe")
