"""BS.to anime series and explicit season references."""

from __future__ import annotations


import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.collectors._name_projection import _names
from anime_mapping_db.title_urls import add_observed

BSTO = "https://bs.to"
BS_PATH = re.compile(r"/serie/([A-Za-z0-9][A-Za-z0-9_-]{0,240})(?:/([1-9][0-9]*))?/?")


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


def bsto_row(url, html):
    u = urlsplit(url)
    m = BS_PATH.fullmatch(u.path)
    if u.netloc != urlsplit(BSTO).netloc or not m or m[2]:
        raise ValueError("Invalid BS.to series card")
    page = Metadata()
    page.feed(html)
    # Do not import non-anime series; match the explicit genre section.
    genres = [
        page.infos[i + 1]
        for i, v in enumerate(page.infos[:-1])
        if v.rstrip(":") == "Genres"
    ]
    if not genres:
        raise ValueError("BS.to genre markup not recognized")
    if not any(re.search(r"\bAnime\b", v, re.I) for v in genres):
        return None
    title = " ".join("".join(page.h2).split())
    names = [v.strip() for v in title.split("|") if v.strip()]
    if not names:
        raise ValueError("Missing BS.to series title")
    row = {
        "id": m[1],
        "title_names": _names(
            {"title": names[0], "aliases": names[1:]},
            (("title", "und", "primary"), ("aliases", "und", "alias")),
        ),
    }
    add_observed(row, "bsto_series", m[1], url, "catalogue_page")
    for link in page.links:
        address = urljoin(BSTO, link["href"])
        loc = urlsplit(address)
        season = BS_PATH.fullmatch(loc.path)
        if (
            loc.scheme != "https"
            or loc.netloc != u.netloc
            or loc.query
            or loc.fragment
            or not season
            or season[1] != m[1]
            or not season[2]
        ):
            continue
        # No default season invented. Only explicit season-level links.
        native = m[1] + "?s=" + season[2]
        row.setdefault("external_references", {}).setdefault("bsto_season", []).append(
            native
        )
        add_observed(row, "bsto_season", native, address, "season_link")
    return row


def fetch_bsto(client, url):
    if url != BSTO + "/andere-serien":
        raise ValueError("Unexpected BS.to endpoint")
    reader = PublicReader(client, "titles_bsto", BSTO)
    page = Metadata()
    page.feed(reader.get(url).text)
    cards = {}
    for link in page.links:
        address = urljoin(BSTO, link["href"])
        u = urlsplit(address)
        m = BS_PATH.fullmatch(u.path)
        if (
            u.scheme == "https"
            and u.netloc == urlsplit(BSTO).netloc
            and not u.query
            and not u.fragment
            and m
            and not m[2]
        ):
            cards[m[1]] = address
    if (
        not cards
        or len(cards) > reader.paced.policy.max_requests - reader.paced.requests
    ):
        raise ValueError("BS.to catalogue empty or exceeds budget")
    rows = []
    for address in sorted(cards.values()):
        row = bsto_row(address, reader.get(address).text)
        if row:
            rows.append(row)
    if not rows:
        raise ValueError("No explicitly anime-tagged BS.to series")
    return rows


def fetch_titles(client, url, previous=None, target=None):
    return fetch_bsto(client, url)
