"""Compatibility exports for Telegram title collectors."""

from __future__ import annotations

from anime_mapping_db.collectors.onwave_telegram import topic_record as topic_record
from anime_mapping_db.collectors.dublyazhnaya_telegram import (
    flat_file_record as flat_file_record,
)
from anime_mapping_db.collectors.dublyazhnaya_telegram import merge_flat as merge_flat

TELEGRAM_IMPORTERS = frozenset(
    {"titles_onwave_telegram", "titles_dublyazhnaya_telegram"}
)


def fetch_telegram(importer, previous=None):
    from anime_mapping_db.collectors.registry import TITLE_COLLECTORS

    if importer not in TELEGRAM_IMPORTERS:
        raise ValueError("Unsupported Telegram importer")
    return TITLE_COLLECTORS[importer].fetch_titles(None, None, previous)
