"""simkl source catalogue and metadata projection."""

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
from anime_mapping_db.title_urls import add_observed
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.config.title_catalogue_specs import CATALOGUES
from anime_mapping_db.collectors._title_common import (
    _row,
    validate_catalogue,
    known_ids,
)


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


def fetch_titles(client, url, previous=None, target=None, *, importer="titles_simkl"):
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
                    "app-name": "anime-mapping-db",
                    "app-version": "0.4",
                },
            ).json()
            row = project_simkl(payload)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                # A redirect is not an identity assertion. Do not follow
                # it or attach the requested ID to the redirect destination.
                if observed and (
                    recoverable_interruption(exc)
                    or 300 <= exc.response.status_code < 400
                ):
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

    token = os.environ.get("MAPPINGS_SIMKL_CLIENT_ID", "").strip()
    if not token:
        raise ValueError("SIMKL requires a provider-issued client ID")
    headers["simkl-api-key"] = token
