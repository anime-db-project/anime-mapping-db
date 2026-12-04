"""Compatibility exports for AniZone and Tsukuyomi."""

from __future__ import annotations

from anime_mapping_db.collectors._public_http import (
    applicable_disallows as applicable_disallows,
)
from anime_mapping_db.collectors._page_collection import collect_pages as collect_pages
from anime_mapping_db.collectors.anizone import AZ as AZ
from anime_mapping_db.collectors.anizone import AZ_INDEX as AZ_INDEX
from anime_mapping_db.collectors.anizone import AZ_ID as AZ_ID
from anime_mapping_db.collectors.anizone import AniZoneIndex as AniZoneIndex
from anime_mapping_db.collectors.anizone import az_row as az_row
from anime_mapping_db.collectors.anizone import iter_anizone_pages as iter_anizone_pages
from anime_mapping_db.collectors.anizone import fetch_anizone as fetch_anizone
from anime_mapping_db.collectors.tsukuyomi import TS as TS
from anime_mapping_db.collectors.tsukuyomi import TS_BROWSE as TS_BROWSE
from anime_mapping_db.collectors.tsukuyomi import TS_SLUG as TS_SLUG
from anime_mapping_db.collectors.tsukuyomi import ts_row as ts_row
from anime_mapping_db.collectors.tsukuyomi import (
    iter_tsukuyomi_pages as iter_tsukuyomi_pages,
)
from anime_mapping_db.collectors.tsukuyomi import fetch_tsukuyomi as fetch_tsukuyomi

from anime_mapping_db.collectors.tsukuyomi import TsukuyomiReader as CatalogueReader  # noqa: F401
