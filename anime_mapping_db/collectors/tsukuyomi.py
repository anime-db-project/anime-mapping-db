"""Tsukuyomi browse API, identifiers, localized names and permissions."""

from __future__ import annotations


import re
import os
from urllib.parse import urlsplit
from anime_mapping_db.collectors._public_http import (
    CatalogueReader,
    applicable_disallows,
    _normalize_path,
    permits_metadata_url,
)
from anime_mapping_db.collectors._page_collection import collect_pages
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

TS = "https://tsukuyomi.tv"
TS_BROWSE = TS + "/api/library/media/browse"
TS_SLUG = re.compile(r"[A-Za-z0-9_-]{1,240}-([A-Za-z0-9_-]{6})")


class TsukuyomiReader(CatalogueReader):
    def __init__(self, client, importer, origin):
        super().__init__(client, importer, origin)
        self.browse_rules = None
        if (
            importer == "titles_tsukuyomi"
            and origin == TS
            and os.environ.get("MAPPINGS_ENABLE_TSUKUYOMI_TITLES") == "1"
            and os.environ.get("MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED") == "1"
        ):
            self.browse_rules = applicable_disallows(
                self.robots_body,
                self.agent,
                allowed_wildcard_rule="/api/",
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
                if not permits_metadata_url(
                    importer=self.importer, origin=self.origin, url=url
                ):
                    raise ValueError("robots.txt disallows catalogue request")
            return
        super().check_url(url)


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
    reader = TsukuyomiReader(client, "titles_tsukuyomi", TS)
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


def fetch_tsukuyomi(client, url):
    return collect_pages(iter_tsukuyomi_pages(client, url))


def fetch_titles(client, url, previous=None, target=None):
    return fetch_tsukuyomi(client, url)


from anime_mapping_db.title_urls import parse_card_id
from anime_mapping_db.native_ids import positive_id


def write_aliases(conn, rows, dataset):
    provider = "tsukuyomi"
    for row in rows:
        slug = row.get("slug")
        match = TS_SLUG.fullmatch(slug) if isinstance(slug, str) else None
        if (
            match
            and match[1] == row["id"]
            and any(
                claim.get("provider") == "tsukuyomi"
                and claim.get("url") == TS + "/anime/" + slug
                and parse_card_id(claim.get("url")) == ("tsukuyomi", row["id"])
                for claim in row.get("title_urls", [])
            )
        ):
            conn.execute(
                "INSERT OR IGNORE INTO identifier_aliases VALUES('tsukuyomi_slug',?,'tsukuyomi',?,'current',?)",
                (slug, row["id"], dataset),
            )
