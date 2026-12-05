"""Explicit, operator-attested exceptions for authorized metadata routes only."""

from __future__ import annotations

import hashlib
import json
import os
import re
from urllib.parse import urlsplit

# Only collectors which implement a robots-aware metadata transport.
SOURCES = frozenset(
    {
        "titles_anixart",
        "titles_aniliberty_franchises",
        "titles_tsukuyomi",
        "titles_dublyazhnaya",
        "titles_animeone",
        "titles_an1me",
        "titles_animezone",
        "titles_frixysubs",
        "titles_animexin",
        "titles_anoboye",
        "titles_donghuastream",
        "titles_luciferdonghua",
        "titles_franime",
        "titles_animeav1",
        "titles_anizone",
        "titles_latanime",
        "titles_monoschinos",
        "titles_voiranime",
        "titles_animeyard",
        "titles_proxer",
        "titles_animego",
        "titles_onwave",
        "titles_animevost",
        "titles_bsto",
        "tioanime",
        "aniyan",
        "anidream",
        "aninexus",
        "animepahe",
        "animeunity",
        "animeonsen",
        "animewho",
        "hinatasoul",
        "witanime",
        "miruro",
    }
)


def permission_key(importer: str) -> str:
    return f"MAPPINGS_{importer.removeprefix('titles_').upper()}_ROBOTS_ALLOWED_PATHS"


def permission_fingerprint(importer: str) -> str | None:
    if importer not in SOURCES:
        return None
    raw = os.environ.get(permission_key(importer), "").strip()
    return hashlib.sha256(raw.encode()).hexdigest() if raw else None


def approved_paths(importer: str) -> tuple[str, ...]:
    if importer not in SOURCES:
        return ()
    raw = os.environ.get(permission_key(importer), "").strip()
    if not raw:
        return ()
    # Independent title collection/redistribution permission is still required.
    if importer.startswith("titles_"):
        key = f"MAPPINGS_{importer.removeprefix('titles_').upper()}_TITLES_PERMISSION_CONFIRMED"
        if os.environ.get(key) != "1":
            return ()
    try:
        paths = json.loads(raw)
    except (ValueError, TypeError):
        raise ValueError("Invalid authorized robots path configuration") from None
    if not isinstance(paths, list) or not 1 <= len(paths) <= 64:
        raise ValueError("Invalid authorized robots path configuration")
    for path in paths:
        if (
            not isinstance(path, str)
            or not re.fullmatch(
                r"/[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*/?(?:\*)?", path
            )
            or ("*" in path and not path.endswith("/*"))
            or any(part in {".", ".."} for part in path.split("/"))
        ):
            raise ValueError("Invalid authorized robots path configuration")
    return tuple(sorted(set(paths)))


def permits_metadata_url(importer: str, origin: str, url: str) -> bool:
    base, target = urlsplit(origin), urlsplit(url)
    if (
        target.scheme != "https"
        or target.netloc != base.netloc
        or target.fragment
        or target.username
        or target.password
        or "%" in target.path
        or "\\" in target.path
        or "//" in target.path
        or any(p in {".", ".."} for p in target.path.split("/"))
    ):
        return False
    return any(
        target.path.startswith(path[:-1])
        if path.endswith("/*")
        else target.path == path
        for path in approved_paths(importer)
    )
