from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ROOT_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class MappingSourceSpec:
    name: str
    url: str
    importer: str
    required: bool
    license_note: str
    checksum_url: str | None = None
    check_interval: str = "default"
    supplemental: bool = False
    fallback_urls: tuple[str, ...] = ()
    collection_mode: Literal["single", "paginated"] = "single"
    collection_interval_hours: float = 0.0
    credential_env: str | None = None
    permission_env: str | None = None
    reference_only: bool = False


@dataclass(frozen=True, slots=True)
class MappingSettings:
    db_path: Path
    evidence_db_path: Path
    update_max_age_hours: float = 24.0
    wikidata_check_interval_hours: float = 168.0
    request_timeout_seconds: float = 300.0
    keep_downloads: bool = False
    keep_previous: bool = True


def _env_path(name: str, default: str) -> Path:
    raw = str(os.environ.get(name, default) or default).strip()
    path = Path(raw)
    return path if path.is_absolute() else ROOT_DIR / path


def _env_float(name: str, default: float, minimum: float) -> float:
    try:
        value = float(str(os.environ.get(name, default)).strip())
    except ValueError:
        value = default
    return max(minimum, value)


def _env_bool(name: str, default: bool) -> bool:
    value = str(os.environ.get(name, "1" if default else "0") or "").strip().casefold()
    return value not in {"", "0", "false", "no", "off"}


def get_settings() -> MappingSettings:
    return MappingSettings(
        db_path=_env_path("MAPPINGS_DB_PATH", "data/mappings/mappings.db"),
        evidence_db_path=_env_path(
            "MAPPINGS_EVIDENCE_DB_PATH", "data/mappings/mappings-evidence.db"
        ),
        update_max_age_hours=_env_float("MAPPINGS_UPDATE_MAX_AGE_HOURS", 24.0, 0.25),
        wikidata_check_interval_hours=_env_float(
            "MAPPINGS_WIKIDATA_CHECK_INTERVAL_HOURS", 168.0, 1.0
        ),
        request_timeout_seconds=_env_float(
            "MAPPINGS_REQUEST_TIMEOUT_SECONDS", 300.0, 30.0
        ),
        keep_downloads=_env_bool("MAPPINGS_KEEP_DOWNLOADS", False),
        keep_previous=_env_bool("MAPPINGS_KEEP_PREVIOUS", True),
    )


def mappings_db_path() -> Path:
    return get_settings().db_path


def mappings_evidence_db_path() -> Path:
    return get_settings().evidence_db_path


def mappings_update_max_age_hours() -> float:
    return get_settings().update_max_age_hours


def mappings_wikidata_check_interval_hours() -> float:
    return get_settings().wikidata_check_interval_hours


def mappings_request_timeout_seconds() -> float:
    return get_settings().request_timeout_seconds


def mappings_keep_downloads() -> bool:
    return get_settings().keep_downloads


def mappings_keep_previous() -> bool:
    return get_settings().keep_previous
