"""aniyan title-page metadata."""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit


from anime_mapping_db.collectors._native_common import (
    slug_id,
    normalize_syncdata,
    _import_syncdata,
)
from anime_mapping_db.native_ids import positive_id


from anime_mapping_db.collectors._web_catalogue import (
    _same_origin,
    _Metadata,
    _link_ids,
    fetch_web_catalogue as _fetch_web,
)
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

ORIGIN = "https://aniyan.net"
CARD_PATTERN = "/a/([1-9][0-9]*)/[^/]+/?"


def extract_title(url: str, html: str) -> dict:
    provider = "aniyan"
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
    if len(page.sync) != 1:
        raise ValueError("Expected a single native syncData block")
    data = json.loads(page.sync[0])
    if not isinstance(data, dict) or data.get("page") != "anime":
        raise ValueError("Not a title-level syncData record")
    if provider != "aninexus" and str(data.get("anime_id")) != native:
        raise ValueError("Native ID does not match catalogue URL")
    series = data.get("series_url")
    if series and urlsplit(urljoin(url, series)).path.rstrip("/") != urlsplit(
        url
    ).path.rstrip("/"):
        raise ValueError("syncData refers to another title")
    row = {
        "id": data.get("anime_id"),
        "mal": data.get("mal_id", data.get("myanimelist_id")),
        "anilist": data.get("anilist_id"),
        **({"title_names": names} if names else {}),
    }
    add_observed(row, provider, row["id"], url, "catalogue_page", checked_page=True)
    return row


def fetch_web(client, origin):
    if origin != ORIGIN:
        raise ValueError("Unexpected catalogue origin")
    return _fetch_web(
        client, "aniyan", origin, pattern=CARD_PATTERN, extract=extract_title
    )


def normalize_snapshot(path):
    normalize_syncdata(path, "aniyan", positive_id)


def import_aniyan(path, conn):
    yield from _import_syncdata(path, conn, "aniyan", positive_id)
