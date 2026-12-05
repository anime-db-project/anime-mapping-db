"""anisearch source catalogue and metadata projection."""

from __future__ import annotations

from datetime import date
import logging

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


def fetch_anisearch(
    client: httpx.Client, previous: list[dict] | None = None
) -> list[dict]:
    """Incremental lookup of known IDs only; no guessed or brute-force URL ranges."""
    importer = "titles_anisearch"
    paced = PacedClient(client, load_policy(importer), rate_limit_budget=2)
    try:
        ids = known_ids("anisearch")
    except ValueError:
        raise CollectionFailure("missing_id_seed") from None
    if not ids:
        raise CollectionFailure("missing_id_seed")
    rows = {row["id"]: row for row in (previous or [])}
    observed = 0
    today = date.today().isoformat()
    pending = sorted(
        ids,
        key=lambda native: (rows.get(native, {}).get("checked_at", ""), int(native)),
    )
    # Fixed request budget; later runs resume the previous successful snapshot.
    for native in pending[:1000]:
        try:
            payload = paced.get(CATALOGUES[importer][1] + "/" + native + "/full").json()
        except httpx.HTTPError as exc:
            if observed and recoverable_interruption(exc):
                raise PartialCatalogue(list(rows.values()), exc) from None
            raise
        items = payload.get("results")
        if not isinstance(items, list):
            raise ValueError("AniSearch missing results")
        matches = [item for item in items if str(item.get("id")) == native]
        if len(matches) != 1:
            raise ValueError("AniSearch identity mismatch")
        rows[native] = {**project_anisearch(matches[0]), "checked_at": today}
        observed += 1
    logging.info("AniSearch known ID coverage: %d/%d", len(rows), len(ids))
    return validate_catalogue(list(rows.values()))


def fetch_titles(client, url, previous=None, target=None):
    return fetch_anisearch(client, previous)
