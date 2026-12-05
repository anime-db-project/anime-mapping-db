"""Tsukuyomi browse API, identifiers, localized names and permissions."""

from __future__ import annotations


import re
import os
import logging

import httpx
from anime_mapping_db.pipeline.collection_failures import (
    CollectionFailure,
    PartialCatalogue,
    recoverable_interruption,
)
from urllib.parse import urlsplit
from anime_mapping_db.collectors._public_http import (
    CatalogueReader,
    applicable_disallows,
    _normalize_path,
    permits_metadata_url,
)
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
                re.escape(TS_BROWSE)
                + r"\?page=[1-9][0-9]*&perPage=(?:25|50)&sort=title",
                url,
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


def _browse_page(reader, url, page, per_page, expected_total=None):
    if reader.paced.requests >= reader.paced.policy.max_requests:
        raise CollectionFailure("request_budget")
    response = reader.get(
        url + f"?page={page}&perPage={per_page}&sort=title",
        accept="application/json",
    )
    try:
        if "application/json" not in response.headers.get("content-type", "").lower():
            raise CollectionFailure("response_invalid")
        payload = response.json()["data"]["Page"]
        info, items = payload["pageInfo"], payload["media"]
        total, last = info.get("total"), info.get("lastPage")
        if (
            not isinstance(items, list)
            or len(items) > per_page
            or info.get("currentPage") != page
            or info.get("perPage") != per_page
            or type(total) is not int
            or type(last) is not int
            or type(info.get("hasNextPage")) is not bool
            or not 1 <= total <= 100_000
            or last != (total + per_page - 1) // per_page
            or not 1 <= page <= last
            or (expected_total is not None and total != expected_total)
            or info["hasNextPage"] != (page < last)
        ):
            raise CollectionFailure("pagination_invalid")
        return total, [ts_row(item) for item in items]
    except (ValueError, KeyError, TypeError) as exc:
        raise CollectionFailure("response_invalid") from exc


def iter_tsukuyomi_pages(client, url):
    if url != TS_BROWSE:
        raise ValueError("Unexpected Tsukuyomi catalogue endpoint")
    reader = TsukuyomiReader(client, "titles_tsukuyomi", TS)
    reader.paced.rate_limit_budget = 2
    reader.check_url(url)
    total = None
    page = 1
    while True:
        try:
            total, rows = _browse_page(reader, url, page, 50, total)
        except CollectionFailure as exc:
            if exc.reason != "response_size_limit":
                raise
            # This is our local body-size limit, not a server denial.
            # Split the same logical offset only, without raising the size
            # limit or the total request budget.
            logging.warning(
                "Tsukuyomi oversized metadata page %d; trying two smaller pages", page
            )
            try:
                total, first = _browse_page(reader, url, page * 2 - 1, 25, total)
                rows = first
                if page * 2 <= (total + 24) // 25:
                    _, second = _browse_page(reader, url, page * 2, 25, total)
                    rows = first + second
            except httpx.HTTPStatusError as sub:
                if sub.response.status_code == 400:
                    raise CollectionFailure("page_size_unsupported") from None
                raise
            except CollectionFailure as sub:
                if sub.reason in {"response_invalid", "pagination_invalid"}:
                    raise CollectionFailure("page_size_unsupported") from None
                raise
        # Short/empty pages may be valid. The API total includes nonvisible
        # entries and must not be reported as our unique-title count.
        yield rows
        if page == (total + 49) // 50:
            return
        page += 1


def fetch_tsukuyomi(client, url, previous=None):
    rows = {}
    try:
        for page in iter_tsukuyomi_pages(client, url):
            batch = {}
            for row in page:
                native = row["id"]
                if native in batch and batch[native] != row:
                    raise ValueError("Conflicting catalogue identity")
                if native in rows and rows[native] != row:
                    raise ValueError("Conflicting catalogue identity")
                batch[native] = row
            rows.update(batch)
    except Exception as exc:
        # Preserve verified pages on transient or bounded local interruptions.
        # Structural/identity failures and explicit access denials are not
        # accepted as a fresh snapshot.
        bounded = isinstance(exc, CollectionFailure) and exc.reason in {
            "response_size_limit",
            "request_budget",
            "page_size_unsupported",
        }
        if not rows or not (bounded or recoverable_interruption(exc)):
            raise
        prior = {r["id"]: r for r in previous or []}
        prior.update(rows)
        raise PartialCatalogue(list(prior.values()), exc) from None
    if not rows:
        raise ValueError("Empty dynamic catalogue")
    return list(rows.values())


def fetch_titles(client, url, previous=None, target=None):
    return fetch_tsukuyomi(client, url, previous)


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
