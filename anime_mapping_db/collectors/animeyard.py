"""animeyard numbered-title catalogue metadata."""

from __future__ import annotations

import re

from anime_mapping_db.collectors._catalogue_discovery import fetch_numbered_site

ORIGIN = "https://animeyard.org"
SITEMAP_PATTERN = r"/news_pages(?:_?\d+)?\.xml"
CARD_PATTERN = r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-[A-Za-z0-9_-]+\.html"
SLUG_PATTERN = r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-([A-Za-z0-9_-]+)\.html"


def fetch_titles(client, url, previous=None, target=None):
    return fetch_numbered_site(
        client,
        "titles_animeyard",
        "animeyard",
        url,
        previous,
        origin=ORIGIN,
        sitemap_pattern=SITEMAP_PATTERN,
        card_pattern=CARD_PATTERN,
        slug_pattern=SLUG_PATTERN,
    )


from anime_mapping_db.title_urls import parse_card_id


def write_aliases(conn, rows, dataset):
    provider = "animeyard"
    from urllib.parse import urlsplit

    for row in rows:
        slug = row.get("slug")
        for claim in row.get("title_urls", []):
            if claim.get("provider") != provider or parse_card_id(claim.get("url")) != (
                provider,
                row["id"],
            ):
                continue
            match = re.fullmatch(
                r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-([A-Za-z0-9_-]+)\.html",
                urlsplit(claim["url"]).path,
            )
            if match and match[2] == slug:
                conn.execute(
                    "INSERT OR IGNORE INTO identifier_aliases VALUES(?,?,?,?,'current',?)",
                    (provider + "_slug", slug, provider, row["id"], dataset),
                )
