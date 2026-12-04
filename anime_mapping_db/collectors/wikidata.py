"""wikidata source catalogue and metadata projection."""

from __future__ import annotations

import time

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    retry_after,
)
from anime_mapping_db.title_names import (
    clean_name,
)

from anime_mapping_db.config.title_catalogue_specs import CATALOGUES
from anime_mapping_db.collectors._title_common import (
    language_tag,
    _row,
    validate_catalogue,
    _add,
    known_ids,
)


def project_wikidata(item: dict) -> dict:
    names = []
    for field, kind in (("labels", "primary"), ("aliases", "alias")):
        values = item.get(field, {})
        if not isinstance(values, dict):
            raise ValueError("Invalid Wikidata name fields")
        for language, entries in values.items():
            if not isinstance(entries, list):
                entries = [entries]
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError("Invalid Wikidata name entry")
                name = clean_name(entry.get("value"))
                if name:
                    names.append(
                        {
                            "name": name,
                            "language": language_tag(entry.get("language", language)),
                            "kind": kind,
                            "field": field,
                        }
                    )
    return _row("wikidata", item.get("id"), names)


def wikidata_entities(paced: PacedClient, ids: list[str]) -> dict:
    if not 1 <= len(ids) <= 50:
        raise ValueError("Wikidata batch must contain 1-50 IDs")
    params = {
        "action": "wbgetentities",
        "format": "json",
        "ids": "|".join(ids),
        "props": "info|labels|aliases",
        "maxlag": 5,
    }
    for attempt in range(2):
        response = paced.get(CATALOGUES["titles_wikidata"][1], params=params)
        payload = response.json()
        error = payload.get("error")
        if not error:
            entities = payload.get("entities")
            if not isinstance(entities, dict) or set(entities) != set(ids):
                raise ValueError("Incomplete Wikidata entity response")
            return entities
        if error.get("code") != "maxlag":
            raise ValueError("Wikidata API returned an error")
        delay = max(5.0, retry_after(response, 5.0))
        if attempt or delay > 60:
            raise RuntimeError("Wikidata maxlag: defer source until next collection")
        time.sleep(delay)
    raise AssertionError("Unreachable")


def fetch_wikidata(client: httpx.Client) -> list[dict]:
    """Refresh names for previously verified QIDs, not arbitrary Wikidata items."""
    paced = PacedClient(client, load_policy("titles_wikidata"))
    ids = sorted(known_ids("wikidata"), key=lambda value: int(value[1:]))
    rows = {}
    for offset in range(0, len(ids), 50):
        batch = ids[offset : offset + 50]
        entities = wikidata_entities(paced, batch)
        for qid in batch:
            item = entities[qid]
            if item.get("id") != qid or "missing" in item:
                raise ValueError("Wikidata identity changed; refresh mappings first")
            _add(rows, project_wikidata(item))
    return validate_catalogue(list(rows.values()))


def fetch_titles(client, url, previous=None, target=None):
    return fetch_wikidata(client)
