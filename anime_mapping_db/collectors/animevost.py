"""AnimeVost sitemap and title-page parser."""

from __future__ import annotations


import re
import logging
import os
import httpx
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit
from xml.etree import ElementTree
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.collectors._name_projection import _names, _russian_locale
from anime_mapping_db.title_urls import add_observed
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    CollectionFailure,
)

VOST = "https://animevost.org"
VOST_PATH = re.compile(r"/tip/[a-z0-9-]+/([1-9][0-9]*)-([a-z0-9-]+)\.html")


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.h2 = []
        self.links = []
        self.infos = []
        self.capture = None
        self.depth = 0
        self.info_depth = None
        self.span_depth = None
        self.span = []

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag == "a" and at.get("href"):
            self.links.append(at)
        if tag in {
            "br",
            "hr",
            "img",
            "input",
            "meta",
            "link",
            "source",
            "area",
            "wbr",
            "base",
            "col",
            "embed",
            "param",
            "track",
        }:
            return
        self.depth += 1
        if "infos" in (at.get("class") or "").split():
            self.info_depth = self.depth
        if self.info_depth is not None and tag == "span" and self.span_depth is None:
            self.span_depth = self.depth
            self.span = []
        if tag in ("title", "h2") and self.capture is None:
            target = self.title if tag == "title" else self.h2
            if not target:
                self.capture = (self.depth, target)

    def handle_data(self, data):
        if self.capture:
            self.capture[1].append(data)
        if self.span_depth is not None:
            self.span.append(data)

    def handle_endtag(self, tag):
        if tag in {
            "br",
            "hr",
            "img",
            "input",
            "meta",
            "link",
            "source",
            "area",
            "wbr",
            "base",
            "col",
            "embed",
            "param",
            "track",
        }:
            return
        if self.capture and self.capture[0] >= self.depth:
            self.capture = None
        if self.span_depth is not None and self.span_depth >= self.depth:
            self.infos.append(" ".join("".join(self.span).split()))
            self.span_depth = None
        if self.info_depth is not None and self.info_depth >= self.depth:
            self.info_depth = None
        self.depth = max(0, self.depth - 1)


def vost_sitemap_row(url):
    u = urlsplit(url)
    match = VOST_PATH.fullmatch(u.path)
    if (
        u.scheme != "https"
        or u.netloc != urlsplit(VOST).netloc
        or u.query
        or u.fragment
        or not match
    ):
        raise ValueError("Invalid AnimeVost card")
    row = {"id": match[1], "slug": match[2], "title_names": []}
    add_observed(row, "animevost", row["id"], url, "sitemap")
    return row


def vost_row(url, html):
    row = vost_sitemap_row(url)
    page = Metadata()
    page.feed(html)
    # MALSync's title convention: localized / original [edition].
    title = " ".join("".join(page.title).split())
    m = re.fullmatch(r"(.+?)\s*/\s*(.+?)\s*\[[^\]]+\](?:.*)", title)
    if not m:
        raise ValueError("AnimeVost title markup not recognized")
    row["title_names"] = _names(
        {"localized": m[1], "original": m[2]},
        (("localized", "und", "primary"), ("original", "und", "original")),
    )
    _russian_locale(row["title_names"], {"localized"})
    row["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return row


def fetch_vost(client, url, previous=None):
    if url != VOST + "/sitemap.xml":
        raise ValueError("Unexpected AnimeVost endpoint")
    reader = PublicReader(client, "titles_animevost", VOST)
    body = reader.get(url).content
    if b"<!DOCTYPE" in body.upper():
        raise ValueError("Unsafe sitemap")
    root = ElementTree.fromstring(body)
    if root.tag.rsplit("}", 1)[-1] != "urlset":
        raise ValueError("Unexpected sitemap type")
    cards = {}
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "loc" or not node.text:
            continue
        address = node.text
        u = urlsplit(address)
        match = VOST_PATH.fullmatch(u.path)
        if (
            u.scheme == "https"
            and u.netloc == urlsplit(VOST).netloc
            and not u.query
            and not u.fragment
            and match
        ):
            if match[1] in cards and cards[match[1]] != address:
                raise ValueError("Conflicting AnimeVost IDs")
            cards[match[1]] = address
    if not cards:
        raise ValueError("AnimeVost sitemap contains no title IDs")
    rows = {native: vost_sitemap_row(address) for native, address in cards.items()}
    prior = {r["id"]: r for r in previous or []}
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("detail_checked_at")
            and old.get("title_urls") == row["title_urls"]
        ):
            rows[native] = old
    # Public sitemap is an independently complete ID discovery snapshot.
    # Detailed HTML was denied during the audit. Do not retry these pages by
    # default or infer names from slugs. A separate affirmative authorization
    # enables the bounded detail collector.
    if os.environ.get("MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED") != "1":
        logging.info("AnimeVost: %d sitemap IDs; detail requests disabled", len(rows))
        return list(rows.values())
    candidates = sorted(
        rows, key=lambda i: (rows[i].get("detail_checked_at", ""), int(i))
    )
    budget = min(800, reader.paced.policy.max_requests - reader.paced.requests)
    for native in candidates[:budget]:
        try:
            rows[native] = vost_row(cards[native], reader.get(cards[native]).text)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {404, 410}:
                # Missing detail does not invalidate the independently
                # observed sitemap identifier. Rotate this candidate.
                rows[native]["detail_checked_at"] = datetime.now(
                    timezone.utc
                ).isoformat()
                continue
            logging.warning(
                "AnimeVost detail request stopped; preserving sitemap and verified names"
            )
            raise PartialCatalogue(list(rows.values()), exc) from None
        except (ValueError, httpx.TransportError, CollectionFailure) as exc:
            logging.warning(
                "AnimeVost detail collection interrupted; preserving verified rows"
            )
            raise PartialCatalogue(list(rows.values()), exc) from None
    return list(rows.values())


def fetch_titles(client, url, previous=None, target=None):
    return fetch_vost(client, url, previous)


from anime_mapping_db.title_urls import parse_card_id


def write_aliases(conn, rows, dataset):
    provider = "animevost"
    from urllib.parse import urlsplit

    for row in rows:
        for claim in row.get("title_urls", []):
            if claim.get("provider") == "animevost" and parse_card_id(
                claim.get("url")
            ) == ("animevost", row["id"]):
                match = VOST_PATH.fullmatch(urlsplit(claim["url"]).path)
                if match and match[2] == row.get("slug"):
                    conn.execute(
                        "INSERT OR IGNORE INTO identifier_aliases VALUES('animevost_slug',?,'animevost',?,'current',?)",
                        (row["slug"], row["id"], dataset),
                    )
