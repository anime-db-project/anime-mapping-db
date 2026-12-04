"""Compatibility exports and dispatch for native snapshots."""

from __future__ import annotations

from anime_mapping_db.collectors._native_common import slug_id as slug_id
from anime_mapping_db.collectors.docchi import fetch_docchi as fetch_docchi
from anime_mapping_db.collectors.docchi import download_docchi as download_docchi
from anime_mapping_db.collectors.docchi import import_docchi as import_docchi
from anime_mapping_db.collectors.animelib import fetch_animelib as fetch_animelib
from anime_mapping_db.collectors.animelib import (
    enrich_animelib_titles as enrich_animelib_titles,
)
from anime_mapping_db.collectors.animelib import download_animelib as download_animelib
from anime_mapping_db.collectors.animelib import import_animelib as import_animelib
from anime_mapping_db.collectors.adkami import adkami_id as adkami_id
from anime_mapping_db.collectors.adkami import normalize_adkami as normalize_adkami
from anime_mapping_db.collectors.adkami import import_adkami as import_adkami
from anime_mapping_db.collectors.aniyan import import_aniyan as import_aniyan
from anime_mapping_db.collectors.anidream import import_anidream as import_anidream
from anime_mapping_db.collectors.aninexus import import_aninexus as import_aninexus


def normalize_syncdata(path, provider):
    from anime_mapping_db.collectors import aniyan, anidream, aninexus

    return {"aniyan": aniyan, "anidream": anidream, "aninexus": aninexus}[
        provider
    ].normalize_snapshot(path)
