"""animeav1 catalogue metadata."""

from __future__ import annotations

from anime_mapping_db.collectors._catalogue_discovery import fetch_html

ORIGIN = "https://animeav1.com"
CARD_PATTERN = "/media/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"


def fetch_titles(client, url, previous=None, target=None):
    return fetch_html(
        client,
        "titles_animeav1",
        "animeav1",
        url,
        previous,
        origin=ORIGIN,
        pattern=CARD_PATTERN,
    )
