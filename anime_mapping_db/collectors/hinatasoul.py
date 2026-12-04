"""hinatasoul title-page metadata."""

from __future__ import annotations

import re
from urllib.parse import urlsplit


from anime_mapping_db.collectors.malsync_authorized import normalize_authorized
from anime_mapping_db.collectors._native_common import slug_id


from anime_mapping_db.collectors._web_catalogue import (
    _same_origin,
    _Metadata,
    _link_ids,
    fetch_web_catalogue as _fetch_web,
)
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

ORIGIN = "https://hinatasoul.com"
CARD_PATTERN = "/anime(?:-dublado)?/([^/]+)/?"


def extract_title(url: str, html: str) -> dict:
    provider = "hinatasoul"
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
    cls = "mbottom" if provider == "hinatasoul" else "anime-mal"
    row.update(
        _link_ids([link for link in page.links if cls in link.get("class", "").split()])
    )
    row["id"] = native.removesuffix("-dublado")
    if provider != "animepahe" and (not page.h1) and (not page.who):
        if provider != "animeonsen" or not page.meta["ao-content-mal-url"]:
            raise ValueError("Title markup missing")
    if not slug_id(row["id"]):
        raise ValueError("Invalid native title ID")
    add_observed(row, provider, row["id"], url, "catalogue_page", checked_page=True)
    return row


def fetch_web(client, origin):
    if origin != ORIGIN:
        raise ValueError("Unexpected catalogue origin")
    return _fetch_web(
        client, "hinatasoul", origin, pattern=CARD_PATTERN, extract=extract_title
    )


def normalize_snapshot(path):
    normalize_authorized(path, "hinatasoul")
