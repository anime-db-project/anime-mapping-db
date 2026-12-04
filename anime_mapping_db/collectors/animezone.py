"""animezone catalogue metadata."""

from __future__ import annotations

from anime_mapping_db.collectors._catalogue_discovery import fetch_sitemap

ORIGIN = "https://animezone.pl"
SITEMAP_PATTERN = "/sitemap-series-\\d+\\.xml\\.gz"
CARD_PATTERN = "/(?:pl|en)/series/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"


def fetch_titles(client, url, previous=None, target=None):
    return fetch_sitemap(
        client,
        "titles_animezone",
        "animezone",
        url,
        previous,
        origin=ORIGIN,
        subpattern=SITEMAP_PATTERN,
        pattern=CARD_PATTERN,
    )
