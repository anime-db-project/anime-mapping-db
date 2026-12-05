"""Reusable sitemap and HTML catalogue discovery."""

from __future__ import annotations


import gzip
import io
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, parse_qs
from xml.etree import ElementTree
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.title_names import project_names
from anime_mapping_db.pipeline.collection_failures import (
    CollectionFailure,
    PartialCatalogue,
)
import httpx
from anime_mapping_db.title_urls import add_observed

SLUG = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,240}"
MAX_XML = 16_000_000


def sitemap(body):
    if body[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
            body = stream.read(MAX_XML + 1)
    if (
        len(body) > MAX_XML
        or b"<!DOCTYPE" in body.upper()
        or b"<!ENTITY" in body.upper()
    ):
        raise ValueError("Unsafe or oversized sitemap")
    root = ElementTree.fromstring(body)
    kind = root.tag.rsplit("}", 1)[-1]
    if kind not in {"urlset", "sitemapindex"}:
        raise ValueError("Unexpected sitemap type")
    urls = [
        x.text.strip()
        for x in root.iter()
        if x.tag.rsplit("}", 1)[-1] == "loc" and x.text
    ]
    if not urls:
        raise ValueError("Empty sitemap")
    return kind, urls


def on_origin(url, origin):
    u = urlsplit(url)
    return (
        u.scheme == "https" and u.netloc == urlsplit(origin).netloc and not u.fragment
    )


def cards_from_urls(urls, origin, pattern):
    cards = {}
    for url in urls:
        u = urlsplit(url)
        m = re.fullmatch(pattern, u.path)
        if (
            on_origin(url, origin)
            and not u.query
            and m
            and m[1] not in {"anime", "animes", "page", "search", "catalog"}
        ):
            cards.setdefault(m[1], url)
    return cards


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.h1 = []
        self.capture = False
        self.og_title = None

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag in {"a", "link"} and at.get("href"):
            self.links.append(at)
        if tag == "h1" and not self.h1:
            self.capture = True
        if tag == "meta" and at.get("property") == "og:title":
            self.og_title = at.get("content")

    def handle_endtag(self, tag):
        if tag == "h1":
            self.capture = False

    def handle_data(self, data):
        if self.capture:
            self.h1.append(data)


def page_data(body):
    page = Page()
    page.feed(body)
    return page


def row_for(provider, native, url, names=None, field="sitemap"):
    row = {"id": native, "title_names": names or []}
    add_observed(row, provider, native, url, field)
    return row


def enrich(reader, provider, cards, previous, field, *, report_failure=False):
    # Reuse details only when the exact observed URL is unchanged. Names never
    # inferred from slugs. Unconfirmed references stay outside equivalence graph.
    prior = {r["id"]: r for r in previous or []}
    rows = {i: row_for(provider, i, u, field=field) for i, u in cards.items()}
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("detail_checked_at")
            and old.get("title_urls") == row.get("title_urls")
        ):
            rows[native] = old
    budget = max(0, min(50, reader.paced.policy.max_requests - reader.paced.requests))
    from datetime import datetime, timezone

    for native in sorted(rows, key=lambda x: (rows[x].get("detail_checked_at", ""), x))[
        :budget
    ]:
        # A denied card ends enrichment but does not invalidate a complete sitemap.
        try:
            page = page_data(reader.get(cards[native]).text)
        except (ValueError, httpx.HTTPError, CollectionFailure) as exc:
            if report_failure:
                raise PartialCatalogue(list(rows.values()), exc) from None
            break
        title = " ".join("".join(page.h1).split())
        if not title:
            continue
        row = rows[native]
        row["title_names"] = project_names(
            {"title": title}, (("title", "und", "primary"),)
        )
        row["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return list(rows.values())


def discover_sitemap_cards(reader, url, *, origin, subpattern, pattern):
    kind, locations = sitemap(reader.get(url).content)
    if kind == "sitemapindex":
        children = [
            u
            for u in locations
            if on_origin(u, origin)
            and not urlsplit(u).query
            and re.fullmatch(subpattern, urlsplit(u).path)
        ]
        if not children or len(children) > 150:
            raise ValueError("Invalid title sitemap index")
        locations = []
        for child in sorted(set(children)):
            kind, links = sitemap(reader.get(child).content)
            if kind != "urlset":
                raise ValueError("Nested sitemap not supported")
            locations.extend(links)
    cards = cards_from_urls(locations, origin, pattern)
    if not cards:
        raise ValueError("No title-level cards")
    return cards


def fetch_sitemap(
    client, importer, provider, url, previous, *, origin, subpattern, pattern
):
    reader = PublicReader(client, importer, origin)
    cards = discover_sitemap_cards(
        reader, url, origin=origin, subpattern=subpattern, pattern=pattern
    )
    return enrich(reader, provider, cards, previous, "sitemap")


def fetch_html(
    client, importer, provider, url, previous, *, origin, pattern, listing_rows=None
):
    reader = PublicReader(client, importer, origin)
    cards = {}
    seen = set()
    current = url
    projected = {}
    while current:
        if current in seen or len(seen) >= 150:
            raise ValueError("Repeated or excessive catalogue pagination")
        seen.add(current)
        body = reader.get(current).text
        page = page_data(body)
        if listing_rows is not None:
            for row in listing_rows(body, current):
                native = row["id"]
                if native in projected and projected[native] != row:
                    raise ValueError("Conflicting catalogue listing identity")
                projected[native] = row
        cards.update(
            cards_from_urls(
                (urljoin(current, a["href"]) for a in page.links), origin, pattern
            )
        )
        nxt = {
            urljoin(current, a["href"])
            for a in page.links
            if "next" in (a.get("rel") or "").split()
        }
        if not nxt:
            current_page = parse_qs(urlsplit(current).query).get("page", ["1"])
            if len(current_page) == 1 and current_page[0].isdigit():
                number = int(current_page[0]) + 1
                nxt = {
                    urljoin(current, a["href"])
                    for a in page.links
                    if parse_qs(urlsplit(urljoin(current, a["href"])).query)
                    == {"page": [str(number)]}
                    and on_origin(urljoin(current, a["href"]), origin)
                    and urlsplit(urljoin(current, a["href"])).path.rstrip("/")
                    == urlsplit(url).path.rstrip("/")
                }
        if len(nxt) > 1:
            raise ValueError("Ambiguous catalogue pagination")
        current = next(iter(nxt), None)
        if current and (
            not on_origin(current, origin)
            or urlsplit(current).path.rstrip("/") != urlsplit(url).path.rstrip("/")
        ):
            raise ValueError("Unexpected pagination route")
    if not cards:
        raise ValueError("No title cards in catalogue")
    # HTML discovery is partial unless pagination is explicitly exposed; retain
    # prior cards to avoid losing IDs if the visible list is limited.
    if listing_rows is None:
        fresh = enrich(reader, provider, cards, previous, "catalogue_page")
    else:
        # Structured listing titles are already sufficient observations; do
        # not spend the detail request budget fetching the same names again.
        fresh = [
            projected.get(native)
            or row_for(provider, native, address, field="catalogue_page")
            for native, address in cards.items()
        ]
    merged = {r["id"]: r for r in previous or []}
    for row in fresh:
        old = merged.get(row["id"])
        if (
            listing_rows is not None
            and old
            and old.get("title_urls") == row.get("title_urls")
        ):
            # Preserve existing source-attributed names (e.g. original names
            # from historical details) while adding the observed listing name.
            claims = old.get("title_names", []) + row.get("title_names", [])
            row["title_names"] = []
            for claim in claims:
                if claim not in row["title_names"]:
                    row["title_names"].append(claim)
        merged[row["id"]] = row
    return list(merged.values())


def fetch_numbered_site(
    client,
    importer,
    provider,
    url,
    previous,
    *,
    origin,
    sitemap_pattern,
    card_pattern,
    slug_pattern,
):
    reader = PublicReader(client, importer, origin)
    kind, links = sitemap(reader.get(url).content)
    if kind == "sitemapindex":
        children = [
            u
            for u in links
            if on_origin(u, origin)
            and not urlsplit(u).query
            and re.fullmatch(sitemap_pattern, urlsplit(u).path)
        ]
        if not children:
            raise ValueError("Missing title sitemap")
        links = []
        for child in sorted(set(children)):
            kind, locs = sitemap(reader.get(child).content)
            if kind != "urlset":
                raise ValueError("Unexpected title sitemap")
            links.extend(locs)
    elif kind != "urlset":
        raise ValueError("Unexpected title sitemap")
    cards = cards_from_urls(links, origin, card_pattern)
    if not cards:
        raise ValueError("No numbered title cards")
    rows = enrich(reader, provider, cards, previous, "sitemap")
    for row in rows:
        match = re.fullmatch(
            slug_pattern,
            urlsplit(cards[row["id"]]).path,
        )
        if match and match[1] == row["id"]:
            row["slug"] = match[2]
    return rows
