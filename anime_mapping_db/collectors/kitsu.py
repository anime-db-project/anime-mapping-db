"""kitsu source catalogue and metadata projection."""

from __future__ import annotations

import logging


from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.work_catalogue import make_facts
from anime_mapping_db.collectors._title_common import (
    language_tag,
    _id,
    _row,
    validate_catalogue,
    _add,
)

_KITSU_SITES = {
    "myanimelist/anime": "mal",
    "anilist/anime": "anilist",
    "anidb": "anidb",
    "imdb": "imdb",
    "thetvdb": "tvdb",
}


def project_kitsu(item: dict, included: dict) -> dict:
    attrs = item.get("attributes") or {}
    names = project_names(
        attrs,
        (("canonicalTitle", "und", "primary"), ("abbreviatedTitles", "und", "alias")),
    )
    for key, value in (attrs.get("titles") or {}).items():
        names.extend(
            project_names(
                {"titles." + key: value},
                (("titles." + key, language_tag(key), "primary"),),
            )
        )
    refs: dict[str, set[str]] = {}
    for ref in ((item.get("relationships") or {}).get("mappings") or {}).get(
        "data"
    ) or []:
        mapping = included.get((ref.get("type"), str(ref.get("id"))), {})
        data = mapping.get("attributes") or {}
        target = _KITSU_SITES.get(data.get("externalSite"))
        if target and (value := _id(target, data.get("externalId"))):
            refs.setdefault(target, set()).add(value)
    row = _row(
        "kitsu",
        item.get("id"),
        names,
        {key: next(iter(values)) for key, values in refs.items() if len(values) == 1},
    )
    if refs:
        row["external_references"] = {
            key: sorted(values) for key, values in refs.items()
        }
    raw_date = attrs.get("startDate") or ""
    year = (
        int(raw_date[:4])
        if isinstance(raw_date, str)
        and raw_date[:4].isascii()
        and raw_date[:4].isdigit()
        and len(raw_date) >= 4
        else None
    )
    subtype = str(attrs.get("subtype") or "").lower()
    facts = make_facts(year, subtype, attrs.get("episodeCount"))
    if facts:
        row["match_facts"] = facts
    return row


def fetch_titles(client, url, previous=None, target=None, *, max_pages=None):
    importer = "titles_kitsu"
    provider = "kitsu"
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    offset = 0
    while True:
        payload = paced.get(
            url,
            params={
                "page[limit]": 20,
                "page[offset]": offset,
                "sort": "id",
                "fields[anime]": "titles,canonicalTitle,abbreviatedTitles,mappings,startDate,subtype,episodeCount",
                "include": "mappings",
                "fields[mappings]": "externalSite,externalId",
            },
        ).json()
        items = payload["data"]
        included = {
            (item.get("type"), str(item.get("id"))): item
            for item in payload.get("included", [])
        }
        batch = [project_kitsu(item, included) for item in items]
        more = bool(payload.get("links", {}).get("next"))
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
    headers["Accept"] = "application/vnd.api+json"
