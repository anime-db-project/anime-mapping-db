"""donghuastream catalogue metadata."""

from __future__ import annotations

from anime_mapping_db.collectors._catalogue_discovery import fetch_sitemap

ORIGIN = "https://donghuastream.org"
SITEMAP_PATTERN = "/anime-sitemap\\d*\\.xml"
CARD_PATTERN = "/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"


def fetch_titles(client, url, previous=None, target=None):
    return fetch_sitemap(
        client,
        "titles_donghuastream",
        "donghuastream",
        url,
        previous,
        origin=ORIGIN,
        subpattern=SITEMAP_PATTERN,
        pattern=CARD_PATTERN,
    )
