"""hikka source catalogue and metadata projection."""

from __future__ import annotations

import httpx
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    recoverable_interruption,
)

from datetime import date


from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.collectors._title_common import _row, validate_catalogue, _add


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


def fetch_titles(client, url, previous=None, target=None):
    provider = "hikka"
    importer = "titles_hikka"
    paced = PacedClient(client, load_policy(importer), rate_limit_budget=2)
    rows = {}
    page = 1
    while True:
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
        for row in batch:
            _add(rows, row)
        if not more:
            break
        if not batch:
            raise ValueError("Empty catalogue continuation")
        page += 1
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
        try:
            detail = project_hikka(paced.get(f"{url}/{native}").json())
        except httpx.HTTPError as exc:
            if recoverable_interruption(exc):
                raise PartialCatalogue(list(rows.values()), exc) from None
            raise
        if detail["id"] != native or detail.get("mal") != rows[native].get("mal"):
            raise ValueError("Hikka detail identity mismatch")
        rows[native] = {**detail, "checked_at": date.today().isoformat()}
    return validate_catalogue(list(rows.values()))
