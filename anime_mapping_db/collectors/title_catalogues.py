"""Independent ID/name-only sources. Explicit permission is checked before network I/O."""

from __future__ import annotations

import csv
from datetime import date
import gzip
import hashlib
import zipfile
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from xml.etree.ElementTree import iterparse

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    retry_after,
    user_agent,
)
from anime_mapping_db.native_ids import positive_id, enrich_native_ids
from anime_mapping_db.title_urls import add_observed, parse_card_id
from anime_mapping_db.title_names import (
    LANGUAGE_TAG,
    clean_name,
    project_names,
)

# Importer, public identity namespace, verified API family or official dump.
from anime_mapping_db.config.title_catalogue_specs import CATALOGUES
from anime_mapping_db.collectors.candidate_catalogues import NEW_IMPORTERS
from anime_mapping_db.collectors.telegram_catalogues import TELEGRAM_IMPORTERS
from anime_mapping_db.title_names import NATIVE_SOURCES

CROSSREFS = {
    "bsto_season": "season_reference",
    "franime_series": "series_reference",
    "franime_observed_id": "unverified_title_scope",
    "tsukuyomi_observed_id": "unverified_title_scope",
    "dublyazhnaya_telegram_message": "episode_reference",
    "mal": "title_reference",
    "shikimori": "title_reference",
    "anilist": "title_reference",
    "anidb": "title_reference",
    "kitsu": "title_reference",
    "imdb": "series_or_title",
    "tvdb": "series_or_title",
    "kinopoisk": "series_or_title",
    "worldart": "unverified_title_scope",
    "tmdb": "unverified_title_scope",
    "alloha": "unverified_title_scope",
    "sovetromantica": "title_reference",
    "anidub": "title_reference",
    "aniliberty_slug": "slug_reference",
    "tvdb_season": "season_reference",
    "tmdb_movie": "movie_reference",
    "tmdb_tv": "series_reference",
    "crunchyroll_series": "series_reference",
    "crunchyroll_season": "season_reference",
    "kodik_translation": "translation",
    "animethemes_slug": "slug_reference",
    "bangumi": "title_reference",
    "ann": "title_reference",
    "animeplanet": "title_reference",
}

_KITSU_SITES = {
    "myanimelist/anime": "mal",
    "anilist/anime": "anilist",
    "anidb": "anidb",
    "imdb": "imdb",
    "thetvdb": "tvdb",
}
_AKAS = "https://datasets.imdbws.com/title.akas.tsv.gz"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def language_tag(value: object) -> str:
    if not isinstance(value, str):
        return "und"
    parts = value.replace("_", "-").split("-")
    tag = "-".join(
        [parts[0].lower()]
        + [part.title() if len(part) == 4 else part.upper() for part in parts[1:]]
    )
    if value.lower() in ("en_jp", "en-jp"):
        return "ja-Latn"
    # AniDB marks transliterations with x-<language>t.
    transliteration = re.fullmatch(r"x-([a-z]{2,3})t", value.lower())
    if transliteration:
        return transliteration[1] + "-Latn"
    return tag if LANGUAGE_TAG.fullmatch(tag) else "und"


def _id(provider: str, value: object) -> str | None:
    if provider == "dublyazhnaya_telegram_message":
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"[1-9]\d*:[1-9]\d*", value)
            else None
        )
    if provider == "franime_series":
        return (
            value
            if isinstance(value, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,240}", value)
            else None
        )
    if provider in {"bsto_series", "bsto_season"}:
        pattern = r"[A-Za-z0-9][A-Za-z0-9_-]{0,240}" + (
            r"\?s=[1-9][0-9]*" if provider == "bsto_season" else ""
        )
        return (
            value if isinstance(value, str) and re.fullmatch(pattern, value) else None
        )
    if provider == "wikidata":
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"Q[1-9][0-9]*", value)
            else None
        )
    if provider in {
        "hikka",
        "animethemes_slug",
        "animeplanet",
        "aniliberty_slug",
        "crunchyroll_series",
        "crunchyroll_season",
        "tvdb_season",
    }:
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_:-]{1,256}", value)
            else None
        )
    if provider == "imdb":
        return (
            value
            if isinstance(value, str) and re.fullmatch(r"tt[0-9]+", value)
            else None
        )
    return positive_id(value)


def _row(
    provider: str, value: object, names: list[dict], refs: dict | None = None
) -> dict:
    native = _id(provider, value)
    if native is None:
        raise ValueError(f"Invalid {provider} catalogue identity")
    row = {"id": native, "title_names": names}
    for target, raw in (refs or {}).items():
        if target != provider and target in CROSSREFS:
            ref = _id(target, raw)
            if ref:
                row[target] = ref
    return row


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
    return row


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
    return row


def project_anisearch(item: dict) -> dict:
    names = project_names(
        item,
        (
            ("title", "und", "primary"),
            ("title_native", "und", "original"),
            ("synonyms", "und", "alias"),
        ),
    )
    for lang, release in (item.get("releases") or {}).items():
        if not isinstance(release, dict):
            continue
        for name in project_names(
            release,
            (("title", language_tag(lang), "primary"), ("synonyms", "und", "alias")),
        ):
            name["field"] = f"releases.{lang}." + name["field"]
            names.append(name)
    external = item.get("external_ids") or {}
    return _row(
        "anisearch",
        item.get("id"),
        names,
        {"mal": external.get("myanimelist"), "anidb": external.get("anidb")},
    )


def validate_catalogue(rows: object) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Empty title catalogue")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError("Invalid title catalogue identity")
        if row["id"] in seen or not isinstance(row.get("title_names"), list):
            raise ValueError("Duplicate title ID or invalid name projection")
        seen.add(row["id"])
    return rows


def _add(rows: dict, row: dict) -> None:
    if row["id"] in rows:
        raise ValueError("Duplicate title ID during catalogue pagination")
    rows[row["id"]] = row


def fetch_api(
    client: httpx.Client, importer: str, *, max_pages: int | None = None
) -> list[dict]:
    provider, url, _mode = CATALOGUES[importer]
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    offset = 0
    while True:
        if importer == "titles_mal":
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
        elif importer == "titles_shikimori":
            query = (
                "query{animes(page:"
                + str(page)
                + ",limit:50,order:id){id malId name russian english japanese licenseNameRu synonyms url externalLinks{kind url}}}"
            )
            payload = paced.post(url, json={"query": query}).json()
            if payload.get("errors"):
                raise ValueError("Shikimori GraphQL catalogue error")
            items = payload["data"]["animes"]
            batch = [project_shikimori(item) for item in items]
            more = bool(items)
        elif importer == "titles_anilist":
            query = "query($page:Int!){Page(page:$page,perPage:50){pageInfo{hasNextPage} media(type:ANIME,sort:ID){id idMal siteUrl title{romaji english native} synonyms externalLinks{url}}}}"
            payload = paced.post(
                url, json={"query": query, "variables": {"page": page}}
            ).json()
            if payload.get("errors"):
                raise ValueError("AniList GraphQL catalogue error")
            block = payload["data"]["Page"]
            batch = [project_anilist(item) for item in block["media"]]
            more = block["pageInfo"]["hasNextPage"]
        elif importer == "titles_kitsu":
            payload = paced.get(
                url,
                params={
                    "page[limit]": 20,
                    "page[offset]": offset,
                    "sort": "id",
                    "fields[anime]": "titles,canonicalTitle,abbreviatedTitles,mappings",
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
        else:
            raise ValueError("Not a paginated catalogue API")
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


def known_ids(provider: str) -> set[str]:
    path = Path(os.environ.get("MAPPINGS_KNOWN_IDS_DB", "data/mappings/mappings.db"))
    if not path.is_file():
        raise ValueError("A validated previous mapping database is required as ID seed")
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        return {
            value
            for (value,) in conn.execute(
                "SELECT external_id FROM nodes WHERE provider=?", (provider,)
            )
            if _id(provider, value)
        }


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


def fetch_anisearch(
    client: httpx.Client, previous: list[dict] | None = None
) -> list[dict]:
    """Incremental lookup of known IDs only; no guessed or brute-force URL ranges."""
    importer = "titles_anisearch"
    paced = PacedClient(client, load_policy(importer))
    ids = known_ids("anisearch")
    rows = {row["id"]: row for row in (previous or []) if row["id"] in ids}
    today = date.today().isoformat()
    pending = sorted(
        ids,
        key=lambda native: (rows.get(native, {}).get("checked_at", ""), int(native)),
    )
    # Fixed request budget; later runs resume the previous successful snapshot.
    for native in pending[:1000]:
        payload = paced.get(CATALOGUES[importer][1] + "/" + native + "/full").json()
        items = payload.get("results")
        if not isinstance(items, list):
            raise ValueError("AniSearch missing results")
        matches = [item for item in items if str(item.get("id")) == native]
        if len(matches) != 1:
            raise ValueError("AniSearch identity mismatch")
        rows[native] = {**project_anisearch(matches[0]), "checked_at": today}
    logging.info("AniSearch known ID coverage: %d/%d", len(rows), len(ids))
    return validate_catalogue(list(rows.values()))


def parse_anidb(path: Path) -> list[dict]:
    rows = {}
    with gzip.open(path, "rb") as handle:
        for _, anime in iterparse(handle, events=("end",)):
            if anime.tag != "anime":
                continue
            names = []
            for title in anime.findall("title"):
                name = clean_name(title.text)
                if name is None:
                    continue
                kind = title.get("type", "syn")
                names.append(
                    {
                        "name": name,
                        "language": language_tag(title.get(_XML_LANG)),
                        "kind": "primary" if kind in ("main", "official") else "alias",
                        "field": "title:" + kind,
                    }
                )
            _add(rows, _row("anidb", anime.get("aid"), names))
            anime.clear()
    return validate_catalogue(list(rows.values()))


def parse_imdb(basics: Path, akas: Path, ids: set[str]) -> list[dict]:
    rows = {}
    with gzip.open(basics, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if not {"tconst", "primaryTitle", "originalTitle"}.issubset(
            reader.fieldnames or []
        ):
            raise ValueError("IMDb title.basics schema mismatch")
        for item in reader:
            if item.get("tconst") not in ids:
                continue
            names = project_names(
                {key: value for key, value in item.items() if value != r"\N"},
                (
                    ("primaryTitle", "und", "primary"),
                    ("originalTitle", "und", "original"),
                ),
            )
            _add(rows, _row("imdb", item["tconst"], names))
    with gzip.open(akas, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if not {"titleId", "title", "language", "isOriginalTitle"}.issubset(
            reader.fieldnames or []
        ):
            raise ValueError("IMDb title.akas schema mismatch")
        for item in reader:
            if item.get("titleId") not in rows:
                continue
            name = clean_name(item.get("title"))
            if not name or name == r"\N":
                continue
            rows[item["titleId"]]["title_names"].append(
                {
                    "name": name,
                    "language": language_tag(item.get("language")),
                    "kind": "original"
                    if item.get("isOriginalTitle") == "1"
                    else "alias",
                    "field": "title.akas:title",
                }
            )
    return validate_catalogue(list(rows.values()))


def _download_dump(client: httpx.Client, url: str, path: Path) -> None:
    with client.stream("GET", url) as response:
        response.raise_for_status()
        with path.open("wb") as handle:
            size = 0
            for chunk in response.iter_bytes(1024 * 1024):
                size += len(chunk)
                if size > 3 * 1024**3:
                    raise ValueError("Title dump exceeds compressed size budget")
                handle.write(chunk)


def _bangumi_aliases(infobox: object) -> list[str]:
    if not isinstance(infobox, str):
        return []
    block = re.search(r"(?m)^\|别名\s*=\s*(\{[^}]*\}|[^\r\n]*)", infobox)
    if not block:
        return []
    value = block[1].strip()
    if value.startswith("{"):
        return [
            part.rsplit("|", 1)[-1].strip()
            for part in re.findall(r"\[([^\]\r\n]+)\]", value)
        ]
    return [value]


def project_bangumi(item: dict) -> dict:
    return _row(
        "bangumi",
        item.get("id"),
        project_names(
            {**item, "aliases": _bangumi_aliases(item.get("infobox"))},
            (
                ("name", "und", "original"),
                ("name_cn", "zh-Hans", "primary"),
                ("aliases", "und", "alias"),
            ),
        ),
    )


def fetch_bangumi(client: httpx.Client, url: str, target: Path) -> list[dict]:
    info = client.get(url)
    info.raise_for_status()
    asset = info.json()
    address = asset["browser_download_url"]
    if not re.fullmatch(
        r"https://github\.com/bangumi/Archive/releases/download/archive/dump-[0-9TZ.\-]+\.zip",
        address,
    ):
        raise ValueError("Invalid Bangumi archive address")
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        archive = Path(directory) / "bangumi.zip"
        # Public GitHub release assets redirect to the GitHub asset CDN.
        with httpx.Client(
            timeout=client.timeout,
            follow_redirects=True,
            headers={"User-Agent": user_agent()},
        ) as download:
            _download_dump(download, address, archive)
        if asset.get("digest"):
            with archive.open("rb") as handle:
                digest = "sha256:" + hashlib.file_digest(handle, "sha256").hexdigest()
            if digest != asset["digest"]:
                raise ValueError("Bangumi archive checksum mismatch")
        rows = {}
        with zipfile.ZipFile(archive) as zipped:
            entries = [
                entry
                for entry in zipped.infolist()
                if Path(entry.filename).name == "subject.jsonlines"
            ]
            if len(entries) != 1 or entries[0].file_size > 3 * 1024**3:
                raise ValueError("Unexpected Bangumi subject archive")
            with zipped.open(entries[0]) as stream:
                for line in stream:
                    item = json.loads(line)
                    if item.get("type") == 2:
                        _add(rows, project_bangumi(item))
        return validate_catalogue(list(rows.values()))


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


def project_hikka(item: dict) -> dict:
    names = project_names(
        item,
        (
            ("title_ua", "uk", "primary"),
            ("title_en", "en", "primary"),
            ("title_ja", "ja-Latn", "primary"),
            ("title_native", "und", "original"),
            ("synonyms", "und", "alias"),
        ),
    )
    return _row("hikka", item.get("slug"), names, {"mal": item.get("mal_id")})


def fetch_new_paginated(
    client: httpx.Client, importer: str, previous: list[dict] | None
) -> list[dict]:
    provider, url, _ = CATALOGUES[importer]
    paced = PacedClient(client, load_policy(importer))
    rows = {}
    page = 1
    while True:
        if provider == "hikka":
            payload = paced.post(
                url,
                params={"page": page, "size": 100},
                json={"sort": ["created:asc"], "include_multiseason": True},
            ).json()
            batch = [project_hikka(item) for item in payload["list"]]
            pagination = payload["pagination"]
            if pagination["page"] != page:
                raise ValueError("Hikka page mismatch")
            more = page < pagination["pages"]
        else:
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
    if provider == "hikka":
        if len(rows) != pagination["total"]:
            raise ValueError("Hikka catalogue total changed")
        old = {row["id"]: row for row in previous or []}
        for native, row in rows.items():
            prior = old.get(native, {})
            if prior.get("mal") == row.get("mal") and prior.get("checked_at"):
                row["checked_at"] = prior["checked_at"]
                row["title_names"].extend(
                    name
                    for name in prior["title_names"]
                    if name["kind"] == "alias" and name not in row["title_names"]
                )
        pending = sorted(rows, key=lambda key: (rows[key].get("checked_at", ""), key))
        limit = min(250, paced.policy.max_requests - paced.requests)
        for native in pending[:limit]:
            detail = project_hikka(paced.get(f"{url}/{native}").json())
            if detail["id"] != native or detail.get("mal") != rows[native].get("mal"):
                raise ValueError("Hikka detail identity mismatch")
            rows[native] = {**detail, "checked_at": date.today().isoformat()}
    return validate_catalogue(list(rows.values()))


def project_simkl(item: dict) -> dict:
    ids = item["ids"]
    names = project_names(
        item, (("title", "und", "primary"), ("en_title", "en", "primary"))
    )
    for alias in item.get("alt_titles") or []:
        names.extend(
            project_names(
                alias,
                (
                    (
                        "name",
                        "und",
                        "original" if alias.get("type") == "original" else "alias",
                    ),
                ),
            )
        )
    row = _row("simkl", ids.get("simkl", ids.get("simkl_id")), names, ids)
    add_observed(row, "simkl", row["id"], item.get("url"), "url")
    return row


def project_tmdb(provider: str, item: dict) -> dict:
    movie = provider == "tmdb_movie"
    field = "title" if movie else "name"
    language = language_tag(item.get("original_language"))
    names = project_names(
        item, ((field, "en", "primary"), ("original_" + field, language, "original"))
    )
    aliases = item.get("alternative_titles") or {}
    for alias in aliases.get("titles", aliases.get("results", [])):
        names.extend(project_names(alias, (("title", "und", "alias"),)))
    for translation in (item.get("translations") or {}).get("translations", []):
        names.extend(
            project_names(
                translation.get("data") or {},
                ((field, language_tag(translation.get("iso_639_1")), "alias"),),
            )
        )
    ids = item.get("external_ids") or {}
    return _row(
        provider,
        item.get("id"),
        names,
        {"imdb": ids.get("imdb_id") or item.get("imdb_id"), "tvdb": ids.get("tvdb_id")},
    )


def fetch_seeded_titles(
    client: httpx.Client, importer: str, previous: list[dict] | None
) -> list[dict]:
    provider, url, _ = CATALOGUES[importer]
    ids = known_ids(provider)
    if not ids:
        raise ValueError("No verified anime-associated IDs to enrich")
    rows = {row["id"]: row for row in previous or []}
    paced = PacedClient(client, load_policy(importer))
    pending = sorted(
        ids, key=lambda key: (rows.get(key, {}).get("checked_at", ""), int(key))
    )
    for native in pending[:500]:
        try:
            if provider == "simkl":
                payload = paced.get(
                    f"{url}/{native}",
                    params={
                        "app-name": "anime-mapping-db",
                        "app-version": "0.4",
                    },
                ).json()
                row = project_simkl(payload)
            else:
                payload = paced.get(
                    f"{url}/{native}",
                    params={
                        "language": "en-US",
                        "append_to_response": "external_ids,alternative_titles,translations",
                    },
                ).json()
                row = project_tmdb(provider, payload)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            row = rows.get(native, {"id": native, "title_names": []})
        if row["id"] != native:
            raise ValueError("Seeded catalogue identity mismatch")
        rows[native] = {**row, "checked_at": date.today().isoformat()}
    return validate_catalogue(list(rows.values()))


def project_soruly_chinese(payload: object) -> list[dict]:
    """The Chinese field is a locale, not a guarantee of script or language."""
    import unicodedata

    if not isinstance(payload, list) or not payload:
        raise ValueError("Empty soruly catalogue")
    rows = []
    for item in payload:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("title"), str)
            or not isinstance(item.get("synonyms"), list)
            or not all(isinstance(v, str) for v in item["synonyms"])
        ):
            raise ValueError("Invalid soruly title row")
        names = project_names(
            item, (("title", "und", "primary"), ("synonyms", "und", "alias"))
        )
        for claim in names:
            text = claim["name"]
            # Chinese locale supplies context for Han text; Latin-only titles
            # or explicit kana/Hangul remain unlabelled for inference.
            letters = [
                unicodedata.name(ch, "")
                for ch in text
                if unicodedata.category(ch).startswith("L")
            ]
            if any(x.startswith("CJK UNIFIED IDEOGRAPH") for x in letters) and all(
                x.startswith(
                    ("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH", "LATIN")
                )
                for x in letters
            ):
                claim["language"] = "zh"
        if not names or not any(c["kind"] == "primary" for c in names):
            raise ValueError("Missing soruly primary title")
        rows.append(_row("anilist", item.get("id"), names))
    return validate_catalogue(rows)


def download_catalogue(
    importer: str,
    url: str,
    target: Path,
    *,
    timeout: float,
    previous_path: Path | None = None,
) -> None:
    provider, expected, _mode = CATALOGUES[importer]
    source = (
        "SORULY_CHINESE"
        if importer == "titles_soruly_chinese"
        else "BSTO"
        if importer == "titles_bsto"
        else "ONWAVE_TELEGRAM"
        if importer == "titles_onwave_telegram"
        else "DUBLYAZHNAYA_TELEGRAM"
        if importer == "titles_dublyazhnaya_telegram"
        else "FRANIME"
        if importer == "titles_franime"
        else provider.upper()
    )
    if url != expected or (
        provider != "wikidata"
        and os.environ.get(f"MAPPINGS_{source}_TITLES_PERMISSION_CONFIRMED") != "1"
    ):
        raise ValueError(
            "Direct title catalogue requires confirmed collection and distribution permission"
        )
    headers = {"User-Agent": user_agent(), "Accept": "application/json"}
    if provider == "mal":
        token = os.environ.get("MAPPINGS_MAL_CLIENT_ID", "").strip()
        if not token:
            raise ValueError("MAL requires a provider-issued client ID")
        headers["X-MAL-CLIENT-ID"] = token
    if provider == "proxer":
        token = os.environ.get("MAPPINGS_PROXER_API_KEY", "").strip()
        if not token:
            raise ValueError("Proxer API key required")
        headers["proxer-api-key"] = token
    if provider == "kitsu":
        headers["Accept"] = "application/vnd.api+json"
    if provider == "simkl":
        token = os.environ.get("MAPPINGS_SIMKL_CLIENT_ID", "").strip()
        if not token:
            raise ValueError("SIMKL requires a provider-issued client ID")
        headers["simkl-api-key"] = token
    if provider.startswith("tmdb_"):
        token = os.environ.get("MAPPINGS_TMDB_ACCESS_TOKEN", "").strip()
        if not token:
            raise ValueError("TMDB requires a provider-issued read access token")
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(
        timeout=timeout, follow_redirects=False, headers=headers
    ) as client:
        if importer in TELEGRAM_IMPORTERS:
            from anime_mapping_db.collectors.telegram_catalogues import fetch_telegram

            prior = (
                validate_catalogue(json.loads(previous_path.read_text("utf-8")))
                if previous_path
                else None
            )
            rows = validate_catalogue(fetch_telegram(importer, prior))
        elif importer in NEW_IMPORTERS:
            from anime_mapping_db.collectors.candidate_catalogues import fetch_candidate

            prior = (
                validate_catalogue(json.loads(previous_path.read_text("utf-8")))
                if previous_path
                else None
            )
            rows = validate_catalogue(
                fetch_candidate(client, importer, provider, url, prior)
            )
        elif importer == "titles_soruly_chinese":
            response = client.get(url)
            response.raise_for_status()
            if len(response.content) > 8 * 1024 * 1024:
                raise ValueError("Soruly dump exceeds size budget")
            rows = project_soruly_chinese(response.json())
        elif importer in {"titles_onwave", "titles_animevost", "titles_bsto"}:
            from anime_mapping_db.collectors.three_catalogues import (
                fetch_onwave,
                fetch_vost,
                fetch_bsto,
            )

            if importer == "titles_onwave":
                prior = (
                    validate_catalogue(json.loads(previous_path.read_text("utf-8")))
                    if previous_path
                    else None
                )
                rows = fetch_onwave(client, url, prior)
            elif importer == "titles_animevost":
                prior = (
                    validate_catalogue(json.loads(previous_path.read_text("utf-8")))
                    if previous_path
                    else None
                )
                rows = fetch_vost(client, url, prior)
            else:
                rows = fetch_bsto(client, url)
            rows = validate_catalogue(rows)
        elif importer == "titles_animego":
            from anime_mapping_db.collectors.animego import fetch_animego

            rows = fetch_animego(client, url)
        elif provider == "bangumi":
            rows = fetch_bangumi(client, url, target)
        elif provider in {"hikka", "animethemes", "simkl", "tmdb_movie", "tmdb_tv"}:
            prior = (
                validate_catalogue(json.loads(previous_path.read_text("utf-8")))
                if previous_path
                else None
            )
            if provider in {"hikka", "animethemes"}:
                rows = fetch_new_paginated(client, importer, prior)
            else:
                rows = fetch_seeded_titles(client, importer, prior)
        elif provider in ("anidb", "imdb"):
            ids = known_ids("imdb") if provider == "imdb" else None
            if provider == "imdb" and not ids:
                raise ValueError("No known anime-associated IMDb IDs")
            with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                first = Path(tmp) / "titles.gz"
                _download_dump(client, url, first)
                if provider == "anidb":
                    rows = parse_anidb(first)
                else:
                    second = Path(tmp) / "akas.gz"
                    _download_dump(client, _AKAS, second)
                    rows = parse_imdb(first, second, ids)
        elif provider == "wikidata":
            rows = fetch_wikidata(client)
        elif provider == "anisearch":
            previous = (
                validate_catalogue(json.loads(previous_path.read_text("utf-8")))
                if previous_path
                else None
            )
            rows = fetch_anisearch(client, previous)
        else:
            rows = fetch_api(client, importer)
    target.write_text(
        json.dumps(
            sorted(rows, key=lambda row: row["id"]),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )


def import_catalogue(importer: str, path: Path, conn: sqlite3.Connection):
    provider = CATALOGUES[importer][0]
    rows = validate_catalogue(json.loads(path.read_text("utf-8")))
    if (
        importer in NEW_IMPORTERS
        or importer in TELEGRAM_IMPORTERS
        or importer
        in {
            "titles_soruly_chinese",
            "titles_animego",
            "titles_onwave",
            "titles_animevost",
            "titles_bsto",
        }
    ):
        return
    if provider in (
        "shikimori",
        "anilist",
        "kitsu",
        "anisearch",
        "hikka",
        "animethemes",
        "simkl",
    ):
        anchors = tuple(
            key
            for key in ("mal", "shikimori", "anilist", "anidb", "kitsu")
            if key != provider
        )
        yield from enrich_native_ids(
            rows,
            conn,
            namespace=provider,
            lineage=importer,
            anchor_providers=anchors,
            native_id=lambda value: _id(provider, value),
        )


def create_catalogue_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS title_catalogue_ids (
            provider TEXT NOT NULL, external_id TEXT NOT NULL, dataset TEXT NOT NULL,
            PRIMARY KEY(provider, external_id, dataset)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS title_catalogue_references (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            target_provider TEXT NOT NULL, target_id TEXT NOT NULL,
            relation_scope TEXT NOT NULL, dataset TEXT NOT NULL,
            PRIMARY KEY(provider, external_id, target_provider, target_id, dataset)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS title_catalogue_references_reverse
            ON title_catalogue_references(target_provider, target_id);
        CREATE VIEW IF NOT EXISTS title_languages AS
            SELECT DISTINCT language FROM title_names;
        CREATE VIEW IF NOT EXISTS title_source_languages AS
            SELECT dataset, provider, language, COUNT(*) AS names,
                COUNT(DISTINCT external_id) AS titles
            FROM title_names GROUP BY dataset, provider, language;
    """)


def write_catalogue(
    conn: sqlite3.Connection,
    importer: str,
    dataset: str,
    path: Path | None,
    previous_db: Path | None = None,
) -> None:
    if importer not in NATIVE_SOURCES:
        return
    if path is None:
        if previous_db is not None and previous_db.is_file():
            with closing(
                sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
            ) as prior:
                for table in (
                    "title_catalogue_ids",
                    "title_catalogue_references",
                    *(
                        ("identifier_aliases",)
                        if importer
                        in {
                            "titles_animego",
                            "titles_animevost",
                            "titles_an1me",
                            "titles_animeone",
                            "titles_animeyard",
                            "titles_tsukuyomi",
                        }
                        else ()
                    ),
                ):
                    if prior.execute(
                        "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name=?",
                        (table,),
                    ).fetchone():
                        cols = 3 if table == "title_catalogue_ids" else 6
                        conn.executemany(
                            f"INSERT OR IGNORE INTO {table} VALUES ({','.join('?' for _ in range(cols))})",
                            prior.execute(
                                f"SELECT * FROM {table} WHERE dataset=?", (dataset,)
                            ),
                        )
        return
    provider = NATIVE_SOURCES[importer]
    rows = json.loads(path.read_text("utf-8"))
    if importer in CATALOGUES:
        rows = validate_catalogue(rows)
    if not isinstance(rows, list):
        raise ValueError("Invalid native catalogue")
    conn.executemany(
        "INSERT OR IGNORE INTO title_catalogue_ids VALUES (?, ?, ?)",
        ((provider, str(row["id"]), dataset) for row in rows),
    )

    if importer == "titles_tsukuyomi":
        from anime_mapping_db.collectors.dynamic_catalogues import TS_SLUG, TS

        for row in rows:
            slug = row.get("slug")
            match = TS_SLUG.fullmatch(slug) if isinstance(slug, str) else None
            if (
                match
                and match[1] == row["id"]
                and any(
                    claim.get("provider") == "tsukuyomi"
                    and claim.get("url") == TS + "/anime/" + slug
                    and parse_card_id(claim.get("url")) == ("tsukuyomi", row["id"])
                    for claim in row.get("title_urls", [])
                )
            ):
                conn.execute(
                    "INSERT OR IGNORE INTO identifier_aliases VALUES('tsukuyomi_slug',?,'tsukuyomi',?,'current',?)",
                    (slug, row["id"], dataset),
                )

    if importer == "titles_an1me":
        for row in rows:
            slug = row.get("slug")
            if (
                positive_id(row["id"]) == row["id"]
                and isinstance(slug, str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,240}", slug)
                and any(
                    claim.get("provider") == "an1me_slug"
                    and parse_card_id(claim.get("url")) == ("an1me_slug", slug)
                    for claim in row.get("title_urls", [])
                )
            ):
                conn.execute(
                    "INSERT OR IGNORE INTO identifier_aliases VALUES('an1me_slug',?,'an1me',?,'current',?)",
                    (slug, row["id"], dataset),
                )

    if importer in {"titles_animeone", "titles_animeyard"}:
        from urllib.parse import urlsplit

        for row in rows:
            slug = row.get("slug")
            for claim in row.get("title_urls", []):
                if claim.get("provider") != provider or parse_card_id(
                    claim.get("url")
                ) != (provider, row["id"]):
                    continue
                match = re.fullmatch(
                    r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-([A-Za-z0-9_-]+)\.html",
                    urlsplit(claim["url"]).path,
                )
                if match and match[2] == slug:
                    conn.execute(
                        "INSERT OR IGNORE INTO identifier_aliases VALUES(?,?,?,?,'current',?)",
                        (provider + "_slug", slug, provider, row["id"], dataset),
                    )

    if importer == "titles_animego":
        from anime_mapping_db.collectors.animego import card

        for row in rows:
            claims = row.get("title_urls", [])
            for claim in claims:
                if (
                    claim.get("provider") == "animego"
                    and (parsed := card(claim.get("url", "")))
                    and parsed[:2] == (row["id"], row.get("slug"))
                ):
                    conn.execute(
                        "INSERT OR IGNORE INTO identifier_aliases VALUES('animego_slug',?,'animego',?,'current',?)",
                        (row["slug"], row["id"], dataset),
                    )

    if importer == "titles_animevost":
        from anime_mapping_db.collectors.three_catalogues import VOST_PATH
        from urllib.parse import urlsplit

        for row in rows:
            for claim in row.get("title_urls", []):
                if claim.get("provider") == "animevost" and parse_card_id(
                    claim.get("url")
                ) == ("animevost", row["id"]):
                    match = VOST_PATH.fullmatch(urlsplit(claim["url"]).path)
                    if match and match[2] == row.get("slug"):
                        conn.execute(
                            "INSERT OR IGNORE INTO identifier_aliases VALUES('animevost_slug',?,'animevost',?,'current',?)",
                            (row["slug"], row["id"], dataset),
                        )

    def references():
        for row in rows:
            raw_refs = row.get("external_references", {})
            for key, scope in CROSSREFS.items():
                if key == provider:
                    continue
                values = raw_refs.get(key, [])
                if row.get(key):
                    values = [*values, row[key]]
                for raw in values:
                    if value := _id(key, raw):
                        yield (
                            provider,
                            str(row["id"]),
                            key,
                            value,
                            (
                                "title_reference"
                                if provider == "shikimori"
                                and key == "worldart"
                                and any(
                                    isinstance(claim, dict)
                                    and claim.get("field") == "externalLinks.url"
                                    and parse_card_id(claim.get("url"))
                                    == ("worldart", value)
                                    for claim in row.get("title_urls", [])
                                )
                                else scope
                            ),
                            dataset,
                        )

    conn.executemany(
        "INSERT OR IGNORE INTO title_catalogue_references VALUES (?, ?, ?, ?, ?, ?)",
        references(),
    )
