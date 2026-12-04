"""Public title metadata from AniZone Livewire and Tsukuyomi browse.

Only use the normal public catalogue protocol. No challenge solving, cookies
from other sessions, playback URLs, account access or inferred upstream IDs.
"""

from __future__ import annotations

import json
import os
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from anime_mapping_db.collectors.crawler_policy import PacedClient, load_policy
from anime_mapping_db.collectors.three_catalogues import PublicReader, _normalize_path
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

AZ = "https://anizone.to"
TS = "https://tsukuyomi.tv"
AZ_INDEX = AZ + "/anime"
TS_BROWSE = TS + "/api/library/media/browse"
AZ_ID = re.compile(r"[A-Za-z0-9]{8}")
TS_SLUG = re.compile(r"[A-Za-z0-9_-]{1,240}-([A-Za-z0-9_-]{6})")
# The catalogue's numeric locale codes are not a documented language map.
# Preserve their source-field attribution and let the existing classifier
# recognize scripts, rather than inventing language labels.


def applicable_disallows(body, agent, *, authorized_browse=False):
    """Combine all wildcard and matching named groups, conservatively.

    The stdlib robot parser returns the first matching wildcard group rather
    than combining multiple wildcard groups. Cloudflare-managed robots may
    contain an initial Allow group followed by site-specific restrictions.
    Keep all applicable Disallow rules, even if an Allow could override them.
    A source-specific authorization may supersede only the generic /api/
    wildcard rule for the exact Tsukuyomi browse route. Named-agent and
    more specific rules remain in force.
    """
    if "<html" in body.lower():
        raise ValueError("Invalid robots document")
    groups = []
    agents, rules, has_rules = [], [], False
    for line in body.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if has_rules:
                groups.append((agents, rules))
                agents, rules, has_rules = [], [], False
            if value:
                agents.append(value.lower())
        elif key in {"allow", "disallow"} and agents:
            has_rules = True
            if key == "disallow" and value:
                if not value.startswith("/"):
                    raise ValueError("Unrecognized robots rule")
                rules.append(value)
    if agents:
        groups.append((agents, rules))
    if not groups:
        raise ValueError("Cannot verify robots.txt")
    ua = agent.lower()
    result = []
    for agents, rules in groups:
        if not any(a == "*" or a in ua for a in agents):
            continue
        for rule in rules:
            if authorized_browse and set(agents) == {"*"} and rule == "/api/":
                continue
            end = rule.endswith("$")
            value = _normalize_path(rule.removesuffix("$"))
            result.append(
                re.compile(
                    "^" + re.escape(value).replace(r"\*", ".*") + ("$" if end else "")
                )
            )
    return result


class CatalogueReader(PublicReader):
    """Apply the project's own and wildcard robots groups without weakening others."""

    def __init__(self, client, importer, origin):
        self.origin = origin
        self.paced = PacedClient(client, load_policy(importer))
        response = self.paced.get(origin + "/robots.txt")
        if response.status_code != 200 or len(response.content) > 1_000_000:
            raise ValueError("Cannot verify robots.txt")
        self.rules = applicable_disallows(
            response.text, client.headers.get("User-Agent", "")
        )
        self.browse_rules = None
        if (
            importer == "titles_tsukuyomi"
            and origin == TS
            and os.environ.get("MAPPINGS_ENABLE_TSUKUYOMI_TITLES") == "1"
            and os.environ.get("MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED") == "1"
        ):
            self.browse_rules = applicable_disallows(
                response.text,
                client.headers.get("User-Agent", ""),
                authorized_browse=True,
            )

    def check_url(self, url):
        # The operator's explicit authorization applies to this one
        # metadata-only endpoint, not to the API namespace in general.
        if self.browse_rules is not None and (
            url == TS_BROWSE
            or re.fullmatch(
                re.escape(TS_BROWSE) + r"\?page=[1-9][0-9]*&perPage=50&sort=title", url
            )
        ):
            u = urlsplit(url)
            path = u.path + ("?" + u.query if u.query else "")
            if any(rule.search(_normalize_path(path)) for rule in self.browse_rules):
                raise ValueError("robots.txt disallows catalogue request")
            return
        super().check_url(url)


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


def ts_row(item):
    slug = item.get("slug")
    match = TS_SLUG.fullmatch(slug) if isinstance(slug, str) else None
    if item.get("type") != "ANIME" or not match:
        raise ValueError("Invalid Tsukuyomi anime card")
    native = match[1]
    title = item.get("title")
    if not isinstance(title, dict):
        raise ValueError("Missing Tsukuyomi titles")
    names = project_names(
        {
            "title.romaji": title.get("romaji"),
            "title.english": title.get("english"),
            "title.native": title.get("native"),
            "synonyms": item.get("synonyms"),
        },
        (
            ("title.romaji", "ja-Latn", "primary"),
            ("title.english", "en", "primary"),
            ("title.native", "und", "original"),
            ("synonyms", "und", "alias"),
        ),
    )
    if not names:
        raise ValueError("Empty Tsukuyomi title")
    row = {"id": native, "slug": slug, "title_names": names}
    if mal := positive_id(item.get("idMal")):
        row["mal"] = mal
    # 'id' usually equals idMal, but not always. Do not equate it with AniList
    # or assert a second native title ID. Preserve only non-redundant observed
    # numeric values as unverified references.
    if (observed := positive_id(item.get("id"))) and observed != row.get("mal"):
        row["external_references"] = {"tsukuyomi_observed_id": [observed]}
    add_observed(row, "tsukuyomi", native, TS + "/anime/" + slug, "public_client_route")
    return row


def iter_tsukuyomi_pages(client, url):
    if url != TS_BROWSE:
        raise ValueError("Unexpected Tsukuyomi catalogue endpoint")
    reader = CatalogueReader(client, "titles_tsukuyomi", TS)
    reader.check_url(url)
    total = last = None
    per_page = 50
    for page in range(1, reader.paced.policy.max_requests):
        response = reader.get(
            url + f"?page={page}&perPage={per_page}&sort=title",
            accept="application/json",
        )
        if "application/json" not in response.headers.get("content-type", "").lower():
            raise ValueError("Tsukuyomi did not return JSON")
        payload = response.json()["data"]["Page"]
        info, items = payload["pageInfo"], payload["media"]
        if (
            not isinstance(items, list)
            or len(items) > per_page
            or info.get("currentPage") != page
            or info.get("perPage") != per_page
            or type(info.get("total")) is not int
            or type(info.get("lastPage")) is not int
            or type(info.get("hasNextPage")) is not bool
            or not 1 <= info["total"] <= 100_000
        ):
            raise ValueError("Invalid Tsukuyomi catalogue pagination")
        if total is None:
            total, last = info["total"], info["lastPage"]
            if (
                last != (total + per_page - 1) // per_page
                or last >= reader.paced.policy.max_requests
            ):
                raise ValueError("Tsukuyomi catalogue exceeds request budget")
        if (total, last) != (info["total"], info["lastPage"]) or info[
            "hasNextPage"
        ] != (page < last):
            raise ValueError("Tsukuyomi pagination changed during collection")
        # The public API returns fewer visible rows than pageInfo.total counts.
        # Short/empty pages are not end-of-catalogue markers.
        yield [ts_row(item) for item in items]
        if page == last:
            return
    raise ValueError("Tsukuyomi catalogue did not reach its last page")


def collect_pages(pages):
    rows = {}
    for page in pages:
        for row in page:
            native = row["id"]
            if native in rows:
                if rows[native] != row:
                    raise ValueError("Conflicting catalogue identity")
                continue
            rows[native] = row
    if not rows:
        raise ValueError("Empty dynamic catalogue")
    return list(rows.values())


def fetch_anizone(client, url):
    return collect_pages(iter_anizone_pages(client, url))


def fetch_tsukuyomi(client, url):
    return collect_pages(iter_tsukuyomi_pages(client, url))
