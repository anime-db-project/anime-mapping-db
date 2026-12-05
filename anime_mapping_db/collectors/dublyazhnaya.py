"""Dublyazhnaya official studio portfolio: published anime titles by Kinopoisk ID."""

from __future__ import annotations

import re
import httpx
from urllib.parse import urlsplit

from anime_mapping_db.collectors._public_http import PublicReader, applicable_disallows
from anime_mapping_db.collectors.crawler_policy import PacedClient, load_policy
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

ORIGIN = "https://dublyajnaya.studio"
CATALOGUE = ORIGIN + "/projects.json"


class StudioReader(PublicReader):
    def __init__(self, client):
        self.origin = ORIGIN
        self.importer = "titles_dublyazhnaya"
        self.paced = PacedClient(client, load_policy("titles_dublyazhnaya"))
        try:
            response = self.paced.get(ORIGIN + "/robots.txt")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise ValueError("Cannot verify studio robots.txt") from exc
            response = exc.response
        if response.status_code == 404:
            # RFC 9309: missing robots resource. Still require the separate
            # collection/redistribution permission gate in download_catalogue.
            self.rules = []
        elif response.status_code == 200 and len(response.content) <= 1_000_000:
            self.rules = applicable_disallows(
                response.text, client.headers.get("User-Agent", "")
            )
        else:
            raise ValueError("Cannot verify studio robots.txt")


def project_catalogue(data):
    if not isinstance(data, dict) or not isinstance(data.get("anime"), list):
        raise ValueError("Unexpected studio catalogue")
    rows = {}
    for item in data["anime"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid studio project")
        if item.get("hidden"):
            continue
        url = item.get("source")
        if not isinstance(url, str):
            raise ValueError("Missing studio project reference")
        u = urlsplit(url)
        match = re.fullmatch(r"/(?:series|film)/([1-9][0-9]*)/?", u.path)
        if (
            u.scheme != "https"
            or u.netloc not in {"www.kinopoisk.ru", "kinopoisk.ru"}
            or u.query
            or u.fragment
            or not match
        ):
            raise ValueError("Unverified studio project identity")
        native = match[1]
        names = project_names(item, (("title", "ru", "primary"),))
        if not names:
            raise ValueError("Missing studio project title")
        row = rows.setdefault(native, {"id": native, "title_names": []})
        for name in names:
            if name not in row["title_names"]:
                row["title_names"].append(name)
        add_observed(row, "kinopoisk", native, url, "projects.source")
    if not rows:
        raise ValueError("Empty studio anime catalogue")
    return [rows[k] for k in sorted(rows)]


def fetch_titles(client, url, previous=None, target=None):
    if url != CATALOGUE:
        raise ValueError("Unexpected studio catalogue endpoint")
    response = StudioReader(client).get(url, accept="application/json")
    if len(response.content) > 1_000_000:
        raise ValueError("Studio catalogue exceeds size limit")
    return project_catalogue(response.json())
