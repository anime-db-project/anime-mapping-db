"""Compatibility exports for separately implemented collectors."""

from __future__ import annotations

from anime_mapping_db.collectors._public_http import PublicReader as PublicReader
from anime_mapping_db.collectors._public_http import _normalize_path as _normalize_path
from anime_mapping_db.collectors.onwave import ONWAVE as ONWAVE
from anime_mapping_db.collectors.onwave import (
    ONWAVE_DETAIL_LIMIT as ONWAVE_DETAIL_LIMIT,
)
from anime_mapping_db.collectors.onwave import onwave_row as onwave_row
from anime_mapping_db.collectors.onwave import fetch_onwave as fetch_onwave
from anime_mapping_db.collectors.animevost import VOST as VOST
from anime_mapping_db.collectors.animevost import VOST_PATH as VOST_PATH
from anime_mapping_db.collectors.animevost import vost_row as vost_row
from anime_mapping_db.collectors.animevost import vost_sitemap_row as vost_sitemap_row
from anime_mapping_db.collectors.animevost import fetch_vost as fetch_vost
from anime_mapping_db.collectors.bsto import BSTO as BSTO
from anime_mapping_db.collectors.bsto import BS_PATH as BS_PATH
from anime_mapping_db.collectors.bsto import bsto_row as bsto_row
from anime_mapping_db.collectors.bsto import fetch_bsto as fetch_bsto
