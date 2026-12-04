"""animethemes source catalogue and metadata projection."""

from __future__ import annotations


from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.title_urls import add_observed, parse_card_id
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.collectors._title_common import (
    _id,
    _row,
    validate_catalogue,
    _add,
)


def _resource_refs(resources: list[dict]) -> dict:
    sites = {
        "MyAnimeList": "mal",
        "AniList": "anilist",
        "AniDB": "anidb",
        "Kitsu": "kitsu",
        "Anime-Planet": "animeplanet",
        "Anime News Network": "ann",
    }
    refs = {}
    for item in resources:
        provider = sites.get(item.get("site"))
        if provider and (native := _id(provider, item.get("external_id"))):
            refs.setdefault(provider, set()).add(native)
    return {key: sorted(values) for key, values in refs.items()}


def project_animethemes(item: dict) -> dict:
    names = project_names(item, (("name", "und", "primary"),))
    names.extend(
        project_names(
            {
                "synonyms": [
                    value.get("text") for value in item.get("animesynonyms", [])
                ]
            },
            (("synonyms", "und", "alias"),),
        )
    )
    refs = _resource_refs(item.get("resources", []))
    row = _row(
        "animethemes", item.get("id"), names, {"animethemes_slug": item.get("slug")}
    )
    row["external_references"] = refs
    for resource in item.get("resources", []):
        if not isinstance(resource, dict):
            continue
        url = resource.get("link")
        if (pair := parse_card_id(url)) and pair[1] in refs.get(pair[0], []):
            add_observed(row, *pair, url, "resources.link")
    for provider, values in refs.items():
        if len(values) == 1:
            row[provider] = values[0]
    return row


def fetch_titles(client, url, previous=None, target=None):
    provider = "animethemes"
    importer = "titles_animethemes"
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    while True:
        payload = paced.get(
            url,
            params={
                "page[number]": page,
                "page[size]": 100,
                "sort": "id",
                "include": "animesynonyms,resources",
                "fields[anime]": "id,name,slug",
                "fields[animesynonym]": "text,type",
                "fields[resource]": "site,external_id",
            },
        ).json()
        batch = [project_animethemes(item) for item in payload["anime"]]
        more = bool(payload["links"].get("next"))
        for row in batch:
            _add(rows, row)
        if not more:
            break
        if not batch:
            raise ValueError("Empty catalogue continuation")
        page += 1
    return validate_catalogue(list(rows.values()))
