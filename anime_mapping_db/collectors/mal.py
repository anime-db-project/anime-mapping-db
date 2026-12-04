"""mal source catalogue and metadata projection."""

from __future__ import annotations

import logging


from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.title_urls import add_observed
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.collectors._title_common import _row, validate_catalogue, _add


def project_mal(item: dict) -> dict:
    names = project_names(item, (("title", "und", "primary"),))
    alternatives = item.get("alternative_titles") or {}
    for name in project_names(
        alternatives,
        (
            ("en", "en", "primary"),
            ("ja", "ja", "original"),
            ("synonyms", "und", "alias"),
        ),
    ):
        name["field"] = "alternative_titles." + name["field"]
        names.append(name)
    row = _row("mal", item.get("id"), names)
    add_observed(row, "mal", row["id"], item.get("url"), "url")
    return row


def fetch_titles(client, url, previous=None, target=None, *, max_pages=None):
    importer = "titles_mal"
    provider = "mal"
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    offset = 0
    while True:
        payload = paced.get(
            url,
            params={
                "ranking_type": "all",
                "limit": 500,
                "offset": offset,
                "fields": "id,title,alternative_titles",
                "nsfw": "true",
            },
        ).json()
        items = payload["data"]
        batch = [project_mal(item["node"]) for item in items]
        more = bool(payload.get("paging", {}).get("next"))
        for row in batch:
            _add(rows, row)
        if not more or (max_pages is not None and page >= max_pages):
            break
        if not batch:
            raise ValueError("Empty page with continuation")
        offset += len(batch)
        page += 1
    logging.info(
        "%s title catalogue: %d IDs, %d requests", provider, len(rows), paced.requests
    )
    return validate_catalogue(list(rows.values()))


def configure_headers(headers):
    import os

    token = os.environ.get("MAPPINGS_MAL_CLIENT_ID", "").strip()
    if not token:
        raise ValueError("MAL requires a provider-issued client ID")
    headers["X-MAL-CLIENT-ID"] = token
