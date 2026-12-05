"""AniZone Livewire catalogue, titles and aliases."""

from __future__ import annotations


import json
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from anime_mapping_db.collectors._public_http import CatalogueReader
from anime_mapping_db.collectors._page_collection import collect_pages
from anime_mapping_db.title_names import project_names
from anime_mapping_db.work_catalogue import make_facts
from anime_mapping_db.title_urls import add_observed

AZ = "https://anizone.to"
AZ_INDEX = AZ + "/anime"
AZ_ID = re.compile(r"[A-Za-z0-9]{8}")


class AniZoneIndex(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.snapshot = None
        self.token = None
        self.endpoint = None
        self.items = None
        self.cursor = None
        self.more = None

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if snapshot := at.get("wire:snapshot"):
            memo = json.loads(snapshot).get("memo", {})
            if memo.get("name") == "pages.anime-index":
                if self.snapshot is not None:
                    raise ValueError("Duplicate AniZone catalogue component")
                self.snapshot = snapshot
        data = at.get("x-data") or ""
        if "loadMore()" in data and "items:" in data:
            # Laravel Js::from serializes a JSON string literal, then JSON.parse
            # in the browser. Decode the two layers without evaluating JS.
            match = re.search(r"items:\s*JSON\.parse\('((?:\\.|[^'\\])*)'\)", data)
            cursor = re.search(r"nextCursor:\s*(?:'([^']*)'|null)", data)
            more = re.search(r"hasMore:\s*(true|false)\b", data)
            if not match or not cursor or not more or self.items is not None:
                raise ValueError("Unrecognized AniZone catalogue markup")
            self.items = json.loads(json.loads('"' + match[1] + '"'))
            self.cursor = cursor[1]
            self.more = more[1] == "true"
        if tag == "script" and at.get("data-csrf") and at.get("data-update-uri"):
            self.token = at["data-csrf"]
            self.endpoint = at["data-update-uri"]


def az_row(item):
    native = item.get("slug")
    address = item.get("url")
    if not isinstance(native, str) or not AZ_ID.fullmatch(native):
        raise ValueError("Invalid AniZone native identity")
    if not isinstance(address, str):
        raise ValueError("Missing AniZone title URL")
    u = urlsplit(address)
    if (
        u.scheme not in {"https", "http"}
        or u.netloc != "anizone.to"
        or u.path != "/anime/" + native
        or u.query
        or u.fragment
    ):
        raise ValueError("AniZone card identity mismatch")
    names = project_names(item, (("main_title", "und", "primary"),))
    title_list = item.get("title_list") or {}
    if isinstance(title_list, list):
        title_list = {str(i): v for i, v in enumerate(title_list)}
    if not isinstance(title_list, dict):
        raise ValueError("Unexpected AniZone title list")
    for code, name in title_list.items():
        if isinstance(code, str) and re.fullmatch(r"[0-9]{1,4}", code):
            field = "title_list." + code
            names.extend(project_names({field: name}, ((field, "und", "alias"),)))
    if not names:
        raise ValueError("Missing AniZone titles")
    row = {"id": native, "title_names": names}
    raw_type = item.get("type")
    fmt = (
        {"TV Series": "tv", "Movie": "movie", "OVA": "ova"}.get(raw_type)
        if isinstance(raw_type, str)
        else None
    )
    facts = make_facts(
        item.get("start_year"),
        fmt,
        item.get("episode_count") if item.get("is_ongoing") is False else None,
    )
    if facts:
        row["match_facts"] = facts
    # The initial JSON may use http, but the verified public card route is
    # HTTPS; keep the observed route and canonical scheme.
    add_observed(row, "anizone", native, AZ + u.path, "catalogue.url")
    return row


def iter_anizone_pages(client, url):
    if url != AZ_INDEX:
        raise ValueError("Unexpected AniZone catalogue endpoint")
    reader = CatalogueReader(client, "titles_anizone", AZ)
    page = AniZoneIndex()
    page.feed(reader.get(url, accept="text/html").text)
    if (
        not isinstance(page.items, list)
        or not page.snapshot
        or not page.token
        or page.endpoint != "/livewire/update"
        or type(page.more) is not bool
    ):
        raise ValueError("Incomplete AniZone catalogue component")
    endpoint = AZ + page.endpoint
    reader.check_url(endpoint)
    items, cursor, more, snapshot = page.items, page.cursor, page.more, page.snapshot
    seen = set()
    while True:
        if not isinstance(items, list) or type(more) is not bool:
            raise ValueError("Invalid AniZone page")
        if more and (
            not items or not isinstance(cursor, str) or not cursor or len(cursor) > 2048
        ):
            raise ValueError("Missing AniZone pagination cursor")
        yield [az_row(item) for item in items]
        if not more:
            return
        if cursor in seen:
            raise ValueError("Repeated AniZone pagination cursor")
        seen.add(cursor)
        # Standard Livewire request from the current public page, using only
        # the cookie jar and ephemeral CSRF/snapshot that the same GET issued.
        response = reader.paced.post(
            endpoint,
            headers={
                "Accept": "application/json",
                "X-Livewire": "",
                "Origin": AZ,
                "Referer": AZ_INDEX,
            },
            json={
                "_token": page.token,
                "components": [
                    {
                        "snapshot": snapshot,
                        "updates": {},
                        "calls": [
                            {"path": "", "method": "loadPage", "params": [cursor]}
                        ],
                    }
                ],
            },
        )
        if (
            response.status_code != 200
            or len(response.content) > 10_000_000
            or "application/json"
            not in response.headers.get("content-type", "").lower()
        ):
            raise ValueError("Unexpected AniZone pagination response")
        components = response.json().get("components")
        if not isinstance(components, list) or len(components) != 1:
            raise ValueError("Unexpected AniZone response components")
        component = components[0]
        snapshot = component.get("snapshot")
        if (
            not isinstance(snapshot, str)
            or json.loads(snapshot).get("memo", {}).get("name") != "pages.anime-index"
        ):
            raise ValueError("AniZone catalogue snapshot changed")
        dispatches = component.get("effects", {}).get("dispatches", [])
        events = [
            x.get("params") for x in dispatches if x.get("name") == "items-loaded"
        ]
        if len(events) != 1 or not isinstance(events[0], dict):
            raise ValueError("Missing AniZone pagination event")
        result = events[0]
        items, cursor, more = (
            result.get("items"),
            result.get("nextCursor"),
            result.get("hasMore"),
        )


def fetch_anizone(client, url):
    return collect_pages(iter_anizone_pages(client, url))


def fetch_titles(client, url, previous=None, target=None):
    return fetch_anizone(client, url)
