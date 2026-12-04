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

from anime_mapping_db.work_catalogue import make_facts, related, add_resource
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
    date = item.get("startDate") or {}
    format = str(item.get("format") or "").lower()
    facts = make_facts(date.get("year"), format, item.get("episodes"))
    if facts:
        row["match_facts"] = facts
    for edge in (item.get("relations") or {}).get("edges") or []:
        node = edge.get("node") or {}
        relation = str(edge.get("relationType") or "").lower()
        from anime_mapping_db.work_catalogue import RELATIONS
        from anime_mapping_db.native_ids import positive_id

        if (
            node.get("type") == "ANIME"
            and relation in RELATIONS
            and (target := positive_id(node.get("id")))
        ):
            if target != row["id"]:
                related(row, "anilist", target, relation, "relations.edges")
    for link in item.get("externalLinks") or []:
        if not isinstance(link, dict):
            continue
        site = str(link.get("site") or "").casefold()
        kind = (
            "official_website"
            if site in {"official site", "official website"}
            else "wikipedia"
            if site == "wikipedia"
            else "social"
            if link.get("type") == "SOCIAL"
            else None
        )
        if kind:
            add_resource(
                row,
                link.get("url"),
                kind,
                "externalLinks.url",
                link.get("language") or "und",
            )
    return row


def fetch_titles(client, url, previous=None, target=None, *, max_pages=None):
    importer = "titles_anilist"
    provider = "anilist"
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    offset = 0
    while True:
        query = "query($page:Int!){Page(page:$page,perPage:50){pageInfo{hasNextPage} media(type:ANIME,sort:ID){id idMal siteUrl title{romaji english native} synonyms startDate{year} format episodes relations{edges{relationType node{id type}}} externalLinks{url site type language}}}}"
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
