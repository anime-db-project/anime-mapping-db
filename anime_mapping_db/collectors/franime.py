"""franime title catalogue."""

from __future__ import annotations


import re
from urllib.parse import urlsplit, parse_qs
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.collectors._catalogue_discovery import SLUG, on_origin


def fetch_franime(client, url):
    origin = "https://franime.fr"
    reader = PublicReader(client, "titles_franime", origin)
    rows = {}
    for address in reader.get(url, accept="text/plain").text.splitlines():
        u = urlsplit(address.strip())
        m = re.fullmatch(r"/anime/(" + SLUG + r")/?", u.path)
        q = parse_qs(u.query)
        season = q.get("s", [])
        observed = q.get("anime_id", [])
        if (
            not on_origin(address, origin)
            or not m
            or len(season) != 1
            or not re.fullmatch(r"[1-9]\d*", season[0])
        ):
            continue
        # The numeric anime_id may be upstream Kitsu; do not claim independent
        # numeric IDs without evidence. The observed slug+season is scoped.
        native = m[1] + "?s=" + season[0]
        row = rows.setdefault(
            native,
            {
                "id": native,
                "title_names": [],
                "external_references": {"franime_series": [m[1]]},
            },
        )
        if len(observed) == 1 and re.fullmatch(r"[1-9]\d*", observed[0]):
            values = row["external_references"].setdefault("franime_observed_id", [])
            if observed[0] not in values:
                values.append(observed[0])
    if not rows:
        raise ValueError("Empty FRAnime catalogue")
    return list(rows.values())


def fetch_titles(client, url, previous=None, target=None):
    return fetch_franime(client, url)
