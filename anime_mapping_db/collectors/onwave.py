"""OnWave public API catalogue."""

from __future__ import annotations

import httpx
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    recoverable_interruption,
)


import logging
from datetime import datetime, timezone
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.collectors._name_projection import _names, _russian_locale
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_urls import add_observed

ONWAVE = "https://onwavedub.org"
ONWAVE_DETAIL_LIMIT = 800


def onwave_row(item, *, detail=False):
    native = positive_id(item.get("id"))
    if not native:
        raise ValueError("Invalid OnWave ID")
    names = _names(
        item,
        (
            ("title", "und", "primary"),
            ("originalTitle", "und", "original"),
            ("alternateTitle", "und", "alias"),
        ),
    )
    row = {
        "id": native,
        "title_names": _russian_locale(names, {"title", "alternateTitle"}),
    }
    # Card identity is independently verified from API id.
    add_observed(
        row, "onwave", native, ONWAVE + "/anime/" + native, "public_client_route"
    )
    if detail:
        if item.get("shikimoriId") not in (None, "", 0, "0"):
            ref = positive_id(item["shikimoriId"])
            if ref:
                row["shikimori"] = ref
            else:
                logging.warning(
                    "OnWave ignored invalid Shikimori reference for ID %s", native
                )
        row["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return row


def fetch_onwave(client, url, previous=None):
    if url != ONWAVE + "/api/v1/catalog":
        raise ValueError("Unexpected OnWave endpoint")
    reader = PublicReader(client, "titles_onwave", ONWAVE)
    reader.paced.rate_limit_budget = 2
    rows = {}
    total = per_page = None
    page = 1
    while True:
        payload = reader.get(
            url + "?page=" + str(page), accept="application/json"
        ).json()
        meta = payload["pagination"]
        items = payload["items"]
        if (
            type(meta.get("page")) is not int
            or meta["page"] != page
            or type(meta.get("perPage")) is not int
            or not 1 <= meta["perPage"] <= 500
            or type(meta.get("total")) is not int
            or not 1 <= meta["total"] <= 100000
            or not isinstance(items, list)
        ):
            raise ValueError("Invalid OnWave pagination")
        if total is None:
            total, per_page = meta["total"], meta["perPage"]
            pages = (total + per_page - 1) // per_page
            if pages > reader.paced.policy.max_requests - 1:
                raise ValueError("OnWave catalogue exceeds list request budget")
        if (total, per_page) != (meta["total"], meta["perPage"]) or len(items) != min(
            per_page, total - (page - 1) * per_page
        ):
            raise ValueError("Incomplete or changed OnWave catalogue")
        for item in items:
            row = onwave_row(item)
            if row["id"] in rows:
                raise ValueError("Duplicate OnWave ID")
            rows[row["id"]] = row
        if len(rows) == total:
            break
        page += 1
    prior = {r["id"]: r for r in previous or []}
    # Only reuse a previous detail when its observed primary title agrees.
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("detail_checked_at")
            and [x for x in old["title_names"] if x["kind"] == "primary"]
            == [x for x in row["title_names"] if x["kind"] == "primary"]
        ):
            rows[native] = old
    candidates = sorted(
        rows, key=lambda i: (rows[i].get("detail_checked_at", ""), int(i))
    )
    budget = min(
        ONWAVE_DETAIL_LIMIT, reader.paced.policy.max_requests - reader.paced.requests
    )
    for native in candidates[:budget]:
        # Only the public title endpoint, with no episode/player parameters.
        try:
            item = reader.get(
                ONWAVE + "/api/v1/anime/" + native, accept="application/json"
            ).json()
        except httpx.HTTPError as exc:
            if recoverable_interruption(exc):
                raise PartialCatalogue(list(rows.values()), exc) from None
            raise
        row = onwave_row(item, detail=True)
        if row["id"] != native:
            raise ValueError("OnWave detail ID mismatch")
        if [x for x in row["title_names"] if x["kind"] == "primary"] != [
            x for x in rows[native]["title_names"] if x["kind"] == "primary"
        ]:
            raise ValueError("OnWave detail title mismatch")
        rows[native] = row
    return list(rows.values())


def fetch_titles(client, url, previous=None, target=None):
    return fetch_onwave(client, url, previous)


def title_url_basis(row, provider, value, url, field):
    if (
        provider == "onwave"
        and value == row.get("id")
        and field == "public_client_route"
        and url == f"https://onwavedub.org/anime/{value}"
    ):
        return "formatter"
    return "observed"
