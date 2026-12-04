"""anilist source catalogue and metadata projection."""

from __future__ import annotations

import logging


from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.title_urls import add_observed, parse_card_id
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.collectors._title_common import _row, validate_catalogue, _add


def project_anilist(item: dict) -> dict:
    names = project_names(item, (("synonyms", "und", "alias"),))
    for name in project_names(
        item.get("title") or {},
        (
            ("romaji", "ja-Latn", "primary"),
            ("english", "en", "primary"),
            ("native", "und", "original"),
        ),
    ):
        name["field"] = "title." + name["field"]
        names.append(name)
    # Native titles can be Chinese or Korean; do not label them Japanese by default.
    row = _row("anilist", item.get("id"), names, {"mal": item.get("idMal")})
    add_observed(row, "anilist", row["id"], item.get("siteUrl"), "siteUrl")
    for link in item.get("externalLinks") or []:
        if isinstance(link, dict) and (pair := parse_card_id(link.get("url"))):
            if pair[0] != "anilist":
                add_observed(row, *pair, link["url"], "externalLinks.url")
    return row


def fetch_titles(client, url, previous=None, target=None, *, max_pages=None):
    importer = "titles_anilist"
    provider = "anilist"
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    offset = 0
    while True:
        query = "query($page:Int!){Page(page:$page,perPage:50){pageInfo{hasNextPage} media(type:ANIME,sort:ID){id idMal siteUrl title{romaji english native} synonyms externalLinks{url}}}}"
        payload = paced.post(
            url, json={"query": query, "variables": {"page": page}}
        ).json()
        if payload.get("errors"):
            raise ValueError("AniList GraphQL catalogue error")
        block = payload["data"]["Page"]
        batch = [project_anilist(item) for item in block["media"]]
        more = block["pageInfo"]["hasNextPage"]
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
