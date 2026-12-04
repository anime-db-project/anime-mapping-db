"""frixysubs catalogue metadata."""

from __future__ import annotations

from anime_mapping_db.collectors._catalogue_discovery import fetch_sitemap

ORIGIN = "https://frixysubs.pl"
SITEMAP_PATTERN = "/FrixySubsAnime-sitemap\\.xml\\.gz"
CARD_PATTERN = "/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"


def fetch_titles(client, url, previous=None, target=None):
    return fetch_sitemap(
        client,
        "titles_frixysubs",
        "frixysubs",
        url,
        previous,
        origin=ORIGIN,
        subpattern=SITEMAP_PATTERN,
        pattern=CARD_PATTERN,
    )
