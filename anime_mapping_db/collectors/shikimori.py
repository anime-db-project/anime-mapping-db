"""shikimori source catalogue and metadata projection."""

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

from anime_mapping_db.work_catalogue import make_facts, add_resource, related
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.collectors._title_common import _row, validate_catalogue, _add


def project_shikimori(item: dict) -> dict:
    names = project_names(
        item,
        (
            ("name", "und", "primary"),
            ("russian", "ru", "primary"),
            ("english", "en", "primary"),
            ("japanese", "ja", "original"),
            ("licenseNameRu", "ru", "alias"),
            ("synonyms", "und", "alias"),
        ),
    )
    row = _row("shikimori", item.get("id"), names, {"mal": item.get("malId")})
    add_observed(row, "shikimori", row["id"], item.get("url"), "url")
    refs = {}
    kinds = {"world_art": "worldart", "kinopoisk": "kinopoisk"}
    for link in item.get("externalLinks") or []:
        if not isinstance(link, dict):
            continue
        provider = kinds.get(link.get("kind"))
        pair = parse_card_id(link.get("url"))
        if provider and pair and pair[0] == provider:
            refs.setdefault(provider, set()).add(pair[1])
            add_observed(row, provider, pair[1], link["url"], "externalLinks.url")
    if refs:
        row["external_references"] = {p: sorted(values) for p, values in refs.items()}
    aired = item.get("airedOn") or {}
    facts = make_facts(
        aired.get("year"), str(item.get("kind") or "").lower(), item.get("episodes")
    )
    if facts:
        row["match_facts"] = facts
    for link in item.get("externalLinks") or []:
        if not isinstance(link, dict):
            continue
        kind = {
            "official_site": "official_website",
            "wikipedia": "wikipedia",
            "twitter": "social",
        }.get(link.get("kind"))
        if kind:
            add_resource(row, link.get("url"), kind, "externalLinks.url")
    # The official GraphQL RelatedType exposes anime and manga separately.
    # Preserve only explicit anime-to-anime relations, never names of franchises
    # or the internal ID of the relation record itself.
    kinds = {
        "prequel": "prequel",
        "sequel": "sequel",
        "side_story": "side_story",
        "parent_story": "parent",
        "alternative_version": "alternative",
        "summary": "summary",
        "spin_off": "spin_off",
        "other": "other",
    }
    for claim in item.get("related") or []:
        if not isinstance(claim, dict):
            continue
        anime = claim.get("anime")
        relation = kinds.get(str(claim.get("relationKind") or "").lower())
        if not isinstance(anime, dict) or claim.get("manga") or not relation:
            continue
        target = positive_id(anime.get("id"))
        if target and target != row["id"]:
            related(row, "shikimori", target, relation, "related.relationKind")
    return row


def fetch_titles(client, url, previous=None, target=None, *, max_pages=None):
    importer = "titles_shikimori"
    provider = "shikimori"
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    offset = 0
    while True:
        query = (
            "query{animes(page:"
            + str(page)
            + ",limit:50,order:id){id malId name russian english japanese licenseNameRu synonyms url kind episodes airedOn{year} externalLinks{kind url} related{relationKind anime{id}}}}"
        )
        payload = paced.post(url, json={"query": query}).json()
        if payload.get("errors"):
            raise ValueError("Shikimori GraphQL catalogue error")
        items = payload["data"]["animes"]
        batch = [project_shikimori(item) for item in items]
        more = bool(items)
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


def reference_scope(row, key, value, scope):
    if key == "worldart" and any(
        isinstance(claim, dict)
        and claim.get("field") == "externalLinks.url"
        and parse_card_id(claim.get("url")) == ("worldart", value)
        for claim in row.get("title_urls", [])
    ):
        return "title_reference"
    return scope
