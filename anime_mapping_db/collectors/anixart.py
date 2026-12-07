"""Public Anixart release-card metadata, with explicit authorized ID seeds."""

import json
import logging
import os
import re

import httpx
from html.parser import HTMLParser
from datetime import datetime, timezone

from anime_mapping_db.collectors._public_http import CatalogueReader
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed
from anime_mapping_db.work_catalogue import make_facts
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    CollectionFailure,
)

ORIGIN = "https://anixart-app.com"
ID = re.compile(r"[1-9][0-9]{0,9}")
FORMATS = {
    "Сериал": "tv",
    "Фильм": "movie",
    "OVA": "ova",
    "ONA": "ona",
    "Спешл": "special",
}


class _State(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("id") == "ng-state":
            self.active = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.parts.append(data)


def project_card(native, html):
    if not ID.fullmatch(native):
        raise ValueError("Invalid Anixart release ID")
    parser = _State()
    parser.feed(html)
    state = json.loads("".join(parser.parts))
    envelope = state.get("release-" + native)
    if not isinstance(envelope, dict) or envelope.get("code") != 0:
        raise ValueError("Missing Anixart release state")
    item = envelope.get("release")
    if (
        not isinstance(item, dict)
        or type(item.get("id")) is not int
        or str(item["id"]) != native
        or item.get("is_deleted")
    ):
        raise ValueError("Unexpected Anixart release identity")
    alt = item.get("title_alt")
    alt = alt.splitlines() if isinstance(alt, str) else []
    names = project_names(
        {
            "title_ru": item.get("title_ru"),
            "title_original": item.get("title_original"),
            "title_alt": alt,
        },
        (
            ("title_ru", "ru", "primary"),
            ("title_original", "und", "original"),
            ("title_alt", "und", "alias"),
        ),
    )
    if not names:
        raise ValueError("Anixart release has no title")
    row = {"id": native, "title_names": names}
    year = str(item.get("year", ""))
    category = item.get("category")
    fmt = FORMATS.get(category.get("name")) if isinstance(category, dict) else None
    facts = make_facts(
        int(year) if re.fullmatch(r"[0-9]{4}", year) else None,
        fmt,
        item.get("episodes_total"),
    )
    if facts:
        row["match_facts"] = facts
    add_observed(row, "anixart", native, ORIGIN + "/release/" + native, "public_card")
    return row


def seed_ids():
    raw = os.environ.get("MAPPINGS_ANIXART_RELEASE_IDS", "")
    values = {part for part in re.split(r"[,\s]+", raw.strip()) if part}
    if not values or len(values) > 10000 or any(not ID.fullmatch(v) for v in values):
        raise ValueError("Set MAPPINGS_ANIXART_RELEASE_IDS to authorized release IDs")
    return sorted(values, key=int)


def fetch_titles(client, url, previous=None, target=None):
    if (
        url != ORIGIN
        or os.environ.get("MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED") != "1"
    ):
        raise ValueError("Anixart collection requires explicit authorization")
    seeds = seed_ids()
    reader = CatalogueReader(client, "titles_anixart", ORIGIN)
    reader.paced.rate_limit_budget = 2
    rows = {r["id"]: r for r in previous or []}
    # Prioritize missing IDs; after initial import refresh the bounded seed set.
    # No numeric range probing, application API, credentials, or inferred IDs.
    missing = [v for v in seeds if v not in rows]
    queue = missing or seeds
    # Rotate batches by UTC day, including unavailable IDs, so a failed seed
    # cannot permanently starve later ones. Unchanged rows stay byte-stable.
    offset = (
        datetime.now(timezone.utc).date().toordinal() % ((len(queue) + 99) // 100)
    ) * 100
    for native in queue[offset : offset + 100]:
        address = ORIGIN + "/release/" + native
        if reader.paced.requests >= reader.paced.policy.max_requests:
            break
        try:
            rows[native] = project_card(native, reader.get(address).text)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                logging.warning(
                    "Anixart release %s unavailable; not inventing an ID", native
                )
                continue
            if rows:
                raise PartialCatalogue(list(rows.values()), exc) from None
            raise
        except (ValueError, httpx.TransportError, CollectionFailure) as exc:
            if rows:
                raise PartialCatalogue(list(rows.values()), exc) from None
            raise
    return list(rows.values())
