"""LatAnime: extract observed catalogue names without detail requests."""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urljoin

from anime_mapping_db.collectors._catalogue_discovery import (
    cards_from_urls,
    fetch_html,
    row_for,
)
from anime_mapping_db.title_names import project_names

ORIGIN = "https://latanime.org"
CARD_PATTERN = "/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"


class ListingParser(HTMLParser):
    """Only collect the h2 inside a validated card's seriedetails element."""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.rows = []
        self.native = None
        self.address = None
        self.in_details = False
        self.capture = None
        self.title = []
        self.label = []

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag == "a":
            self.native = self.address = None
            self.in_details = False
            self.capture = None
            self.title = []
            self.label = []
            cards = cards_from_urls(
                [urljoin(self.base, at.get("href", ""))], ORIGIN, CARD_PATTERN
            )
            if len(cards) == 1:
                self.native, self.address = next(iter(cards.items()))
        if self.native:
            if tag == "div" and "seriedetails" in (at.get("class") or "").split():
                self.in_details = True
            if self.in_details and tag == "h2":
                self.capture = "title"
            elif (
                self.in_details
                and tag == "span"
                and "opacity-75" in (at.get("class") or "").split()
            ):
                self.capture = "label"

    def handle_data(self, data):
        if self.capture == "title":
            self.title.append(data)
        elif self.capture == "label":
            self.label.append(data)

    def handle_endtag(self, tag):
        if (
            tag == "h2"
            and self.capture == "title"
            or tag == "span"
            and self.capture == "label"
        ):
            self.capture = None
        if tag == "a" and self.native:
            title = " ".join("".join(self.title).split())
            label = " ".join("".join(self.label).split())
            if title:
                row = row_for(
                    "latanime",
                    self.native,
                    self.address,
                    project_names(
                        {"listing.title": title}, (("listing.title", "und", "primary"),)
                    ),
                    "catalogue_page",
                )
                if label in {"Latino", "Castellano", "Subtitulado"}:
                    row["edition_label"] = label
                self.rows.append(row)
            self.native = self.address = self.capture = None
            self.in_details = False


def listing_rows(body, url):
    parser = ListingParser(url)
    parser.feed(body)
    return parser.rows


def fetch_titles(client, url, previous=None, target=None):
    return fetch_html(
        client,
        "titles_latanime",
        "latanime",
        url,
        previous,
        origin=ORIGIN,
        pattern=CARD_PATTERN,
        listing_rows=listing_rows,
    )
