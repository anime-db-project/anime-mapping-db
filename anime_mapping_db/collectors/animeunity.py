"""animeunity title-page metadata."""

from __future__ import annotations

import re
from urllib.parse import urlsplit


from anime_mapping_db.collectors.malsync_authorized import normalize_authorized
from anime_mapping_db.collectors._native_common import slug_id
from anime_mapping_db.native_ids import positive_id


from anime_mapping_db.collectors._web_catalogue import (
    _same_origin,
    _Metadata,
    _link_ids,
    fetch_web_catalogue as _fetch_web,
)
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

ORIGIN = "https://animeunity.cx"
CARD_PATTERN = "/anime/([1-9][0-9]*-[^/]+)/?"


def extract_title(url: str, html: str) -> dict:
    provider = "animeunity"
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
    row.update(_link_ids(page.links))
    if provider != "animepahe" and (not page.h1) and (not page.who):
        if provider != "animeonsen" or not page.meta["ao-content-mal-url"]:
            raise ValueError("Title markup missing")
    if not slug_id(row["id"]):
        raise ValueError("Invalid native title ID")
    add_observed(row, provider, row["id"], url, "catalogue_page", checked_page=True)
    return row


def discover(origin, get, paced, extract):
    # Native archive API after the Inertia redesign. The public client
    # uses current_page, last_page and data[].id/slug. Never retry an
    # access denial by switching to a different endpoint.
    archive = origin + "/api/archive"
    titles = []
    seen_ids = set()
    last = None
    page_size = None
    page = 1
    while last is None or page <= last:
        response = get(f"{archive}?page={page}", accept="application/json")
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Invalid AnimeUnity archive")
        data = payload.get("data")
        end = payload.get("last_page")
        if (
            type(payload.get("current_page")) is not int
            or payload["current_page"] != page
            or type(end) is not int
            or not page <= end <= 1000
            or (last is not None and last != end)
            or not isinstance(data, list)
            or not data
        ):
            raise ValueError("Incomplete AnimeUnity archive")
        last = end
        if page_size is None:
            page_size = len(data)
        if len(data) > page_size or (page < last and len(data) != page_size):
            raise ValueError("Inconsistent AnimeUnity page size")
        for item in data:
            if not isinstance(item, dict):
                raise ValueError("Invalid AnimeUnity title")
            native = positive_id(item.get("id"))
            slug = slug_id(item.get("slug"))
            if native is None or slug is None or native in seen_ids:
                raise ValueError("Invalid or duplicate AnimeUnity title ID")
            seen_ids.add(native)
            titles.append(f"{origin}/anime/{native}-{slug}")
        page += 1
    if len(titles) > paced.policy.max_requests - paced.requests:
        raise ValueError("Full catalogue exceeds source request budget")
    return [extract(url, get(url).text) for url in titles]


def fetch_web(client, origin):
    if origin != ORIGIN:
        raise ValueError("Unexpected catalogue origin")
    return _fetch_web(
        client,
        "animeunity",
        origin,
        pattern=CARD_PATTERN,
        extract=extract_title,
        discover=discover,
    )


def normalize_snapshot(path):
    normalize_authorized(path, "animeunity")
