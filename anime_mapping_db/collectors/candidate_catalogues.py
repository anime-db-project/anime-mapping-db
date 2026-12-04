"""Compatibility exports; actual collectors live in source modules."""

from __future__ import annotations

from anime_mapping_db.collectors._catalogue_discovery import sitemap as sitemap
from anime_mapping_db.collectors._catalogue_discovery import (
    cards_from_urls as cards_from_urls,
)
from anime_mapping_db.collectors._catalogue_discovery import page_data as page_data
from anime_mapping_db.collectors._catalogue_discovery import SLUG as SLUG
from anime_mapping_db.collectors._catalogue_discovery import on_origin as on_origin
from anime_mapping_db.collectors.an1me import fetch_an1me as fetch_an1me
from anime_mapping_db.collectors.franime import fetch_franime as fetch_franime
from anime_mapping_db.collectors.proxer import fetch_proxer as fetch_proxer

NEW_IMPORTERS = frozenset(
    [
        "titles_animezone",
        "titles_frixysubs",
        "titles_animexin",
        "titles_anoboye",
        "titles_donghuastream",
        "titles_luciferdonghua",
        "titles_monoschinos",
        "titles_animeav1",
        "titles_latanime",
        "titles_voiranime",
        "titles_anizone",
        "titles_tsukuyomi",
        "titles_an1me",
        "titles_franime",
        "titles_proxer",
        "titles_animeyard",
        "titles_animeone",
    ]
)


def fetch_candidate(client, importer, provider, url, previous=None):
    from anime_mapping_db.collectors.registry import TITLE_COLLECTORS

    if importer not in NEW_IMPORTERS:
        raise ValueError("Unsupported candidate")
    return TITLE_COLLECTORS[importer].fetch_titles(client, url, previous)


def fetch_sitemap(client, importer, provider, url, previous=None):
    return fetch_candidate(client, importer, provider, url, previous)
