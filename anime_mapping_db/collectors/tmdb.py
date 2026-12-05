"""tmdb source catalogue and metadata projection."""

from __future__ import annotations

from datetime import date

import httpx
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    recoverable_interruption,
    CollectionFailure,
)

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.config.title_catalogue_specs import CATALOGUES
from anime_mapping_db.collectors._title_common import (
    language_tag,
    _row,
    validate_catalogue,
    known_ids,
)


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


def fetch_titles(
    client, url, previous=None, target=None, *, importer="titles_tmdb_movie"
):
    provider, _, _ = CATALOGUES[importer]
    try:
        ids = known_ids(provider)
    except ValueError:
        raise CollectionFailure("missing_id_seed") from None
    if not ids:
        raise CollectionFailure("missing_id_seed")
    rows = {row["id"]: row for row in previous or []}
    paced = PacedClient(client, load_policy(importer), rate_limit_budget=2)
    pending = sorted(
        ids, key=lambda key: (rows.get(key, {}).get("checked_at", ""), int(key))
    )
    observed = 0
    for native in pending[:500]:
        try:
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
                if observed and recoverable_interruption(exc):
                    raise PartialCatalogue(list(rows.values()), exc) from None
                raise
            row = rows.get(native, {"id": native, "title_names": []})
        except httpx.TransportError as exc:
            if observed:
                raise PartialCatalogue(list(rows.values()), exc) from None
            raise
        else:
            observed += 1
        if row["id"] != native:
            raise ValueError("Seeded catalogue identity mismatch")
        rows[native] = {**row, "checked_at": date.today().isoformat()}
    return validate_catalogue(list(rows.values()))


def configure_headers(headers):
    import os

    token = os.environ.get("MAPPINGS_TMDB_ACCESS_TOKEN", "").strip()
    if not token:
        raise ValueError("TMDB requires a provider-issued read access token")
    headers["Authorization"] = f"Bearer {token}"
