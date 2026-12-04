"""proxer title catalogue."""

from __future__ import annotations


import re
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.config.sources import SUSPENDED_IMPORTERS
from anime_mapping_db.title_names import project_names


def fetch_proxer(client, url):
    import os

    if "titles_proxer" in SUSPENDED_IMPORTERS:
        raise ValueError(
            "Proxer API integration suspended pending upstream replacement"
        )
    token = os.environ.get("MAPPINGS_PROXER_API_KEY", "").strip()
    if not token:
        raise ValueError("Proxer API key required")
    reader = PublicReader(client, "titles_proxer", "https://proxer.me")
    rows = {}
    for page in range(1000):
        payload = reader.get(
            url + f"?type=all-anime&p={page}&limit=100", accept="application/json"
        ).json()
        if payload.get("error") != 0 or not isinstance(payload.get("data"), list):
            raise ValueError("Proxer catalogue API error")
        data = payload["data"]
        if not data:
            if rows:
                return list(rows.values())
            raise ValueError("Empty Proxer catalogue")
        before = len(rows)
        for item in data:
            native = str(item["id"])
            if not re.fullmatch(r"[1-9]\d*", native):
                raise ValueError("Invalid Proxer ID")
            if item.get("kat") != "anime":
                continue
            names = project_names(item, (("name", "und", "primary"),))
            row = rows.setdefault(native, {"id": native, "title_names": []})
            for name in names:
                if name not in row["title_names"]:
                    row["title_names"].append(name)
        if len(rows) == before and len(data) == 100:
            raise ValueError("No new anime IDs; Proxer pagination unverified")
        if len(data) < 100:
            if not rows:
                raise ValueError("Empty Proxer anime catalogue")
            return list(rows.values())
    raise ValueError("Proxer pagination exceeds budget")


def fetch_titles(client, url, previous=None, target=None):
    return fetch_proxer(client, url)


def configure_headers(headers):
    import os

    if "titles_proxer" in SUSPENDED_IMPORTERS:
        raise ValueError(
            "Proxer API integration suspended pending upstream replacement"
        )
    token = os.environ.get("MAPPINGS_PROXER_API_KEY", "").strip()
    if not token:
        raise ValueError("Proxer API key required")
    headers["proxer-api-key"] = token
