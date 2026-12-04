from __future__ import annotations

import json
import logging
import re
import os
from urllib.parse import urlencode
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterator

import httpx

from anime_mapping_db.anchors import _union_find_components
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.title_names import project_names
from anime_mapping_db.work_catalogue import related
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.collectors._native_common import slug_id

_PAGE_SIZE = 50
_MAX_PAGES = 500


def _id(value: object) -> str | None:
    if type(value) not in (str, int):
        return None
    text = str(value)
    if not text.isascii() or not text.isdecimal() or text.startswith("0"):
        return None
    return text


def _external_id(row: dict, field: str) -> str | None:
    value = row.get(field)
    return _id(value.get("id")) if isinstance(value, dict) else None


def _fetch_catalog(client: httpx.Client, url: str) -> list[dict]:
    rows: dict[str, dict] = {}
    expected_total = None
    expected_pages = None
    paced = PacedClient(client, load_policy("aniliberty"))
    for page in range(1, _MAX_PAGES + 1):
        response = paced.get(
            url,
            params={
                "page": page,
                "limit": _PAGE_SIZE,
                "include": "id,alias,name,mal.id,shikimori.id",
                "f[sorting]": "YEAR_ASC",
            },
        )
        # Never publish a partial snapshot after rate limiting or other errors.
        response.raise_for_status()
        payload = response.json()
        items = payload["data"]
        pagination = payload["meta"]["pagination"]
        total = pagination["total"]
        pages = pagination["total_pages"]
        if (
            type(total) is not int
            or type(pages) is not int
            or not 0 < total <= _MAX_PAGES * _PAGE_SIZE
            or pages != (total + _PAGE_SIZE - 1) // _PAGE_SIZE
            or pagination["current_page"] != page
            or not isinstance(items, list)
            or len(items) != min(_PAGE_SIZE, total - (page - 1) * _PAGE_SIZE)
        ):
            raise ValueError("Invalid AniLiberty catalog pagination")
        if expected_total is None:
            expected_total, expected_pages = total, pages
        if total != expected_total or pages != expected_pages:
            raise ValueError("AniLiberty catalog changed during pagination")
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Invalid AniLiberty catalog row")
            release = _id(item.get("id"))
            if release is None or release in rows:
                raise ValueError("Invalid or duplicate AniLiberty release ID")
            row = {
                "id": release,
                "mal": _external_id(item, "mal"),
                "shikimori": _external_id(item, "shikimori"),
            }
            if slug := slug_id(item.get("alias")):
                row["slug"] = slug
            name = item.get("name")
            if isinstance(name, dict):
                claims = project_names(
                    name,
                    (
                        ("main", "ru", "primary"),
                        ("english", "und", "primary"),
                        ("alternative", "und", "alias"),
                    ),
                )
                for claim in claims:
                    claim["field"] = "name." + claim["field"]
                if claims:
                    row["title_names"] = claims
            rows[release] = row
        if page == pages:
            if len(rows) != total:
                raise ValueError("Incomplete AniLiberty catalog")
            result = sorted(rows.values(), key=lambda row: int(row["id"]))
            if not any(row["mal"] or row["shikimori"] for row in result):
                raise ValueError("AniLiberty catalog contains no external IDs")
            logging.info(
                "AniLiberty catalog: %d releases, %d MAL, %d Shikimori",
                len(result),
                sum(row["mal"] is not None for row in result),
                sum(row["shikimori"] is not None for row in result),
            )
            return result
    raise ValueError("AniLiberty catalog exceeded page limit")


def download_aniliberty(url: str, target: Path, *, timeout: float) -> None:
    with httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent(),
        },
    ) as client:
        rows = _fetch_catalog(client, url)
    # Canonical ID-only snapshot: scores, metadata and volatile URLs never enter it.
    target.write_text(
        json.dumps(rows, ensure_ascii=True, separators=(",", ":")),
        encoding="utf-8",
    )


def import_aniliberty_enrichment(
    path: Path, runtime_conn: sqlite3.Connection
) -> Iterator[MappingRecord]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    components = _union_find_components(runtime_conn)
    membership = {
        node: group for group, nodes in enumerate(components) for node in nodes
    }
    lookup = {
        (provider, external): node
        for node, provider, external in runtime_conn.execute(
            "SELECT id, provider, external_id FROM nodes "
            "WHERE provider IN ('mal', 'shikimori', 'aniliberty')"
        )
    }
    conflicts = set(
        runtime_conn.execute("SELECT source_node, target_provider FROM conflicts")
    )
    group_ids = {
        (membership[node], provider): external
        for (provider, external), node in lookup.items()
    }
    occupied = {
        membership[node]
        for (provider, _external), node in lookup.items()
        if provider == "aniliberty"
    }
    claims: dict[int, set[str]] = defaultdict(set)
    reverse: dict[str, set[int]] = defaultdict(set)
    candidates = []
    outcomes: Counter[str] = Counter()
    for row in rows:
        release = _id(row.get("id"))
        if release is None:
            outcomes["invalid_id"] += 1
            continue
        anchors = []
        for provider in ("mal", "shikimori"):
            external = _id(row.get(provider))
            node = lookup.get((provider, external))
            if node is not None:
                anchors.append((provider, external, node))
        groups = {membership[node] for _, _, node in anchors}
        for group in groups:
            claims[group].add(release)
            reverse[release].add(group)
        if len(groups) != 1:
            if groups:
                outcomes["conflicting_groups"] += 1
            elif any(_id(row.get(provider)) for provider in ("mal", "shikimori")):
                outcomes["unknown_anchor"] += 1
            else:
                outcomes["no_external_id"] += 1
            continue
        group = next(iter(groups))
        if any(
            _id(row.get(provider)) is not None
            and (group, provider) in group_ids
            and _id(row.get(provider)) != group_ids[(group, provider)]
            for provider in ("mal", "shikimori")
        ):
            outcomes["contradictory_id"] += 1
            continue
        if group in occupied or ("aniliberty", release) in lookup:
            outcomes["existing_namespace"] += 1
            continue
        if any((node, "aniliberty") in conflicts for node in components[group]):
            outcomes["directional_conflict"] += 1
            continue
        if any(
            (node, other) in conflicts
            for provider, _, node in anchors
            for other, _, _ in anchors
            if provider != other
        ):
            outcomes["directional_conflict"] += 1
            continue
        candidates.append((release, group, anchors))

    emitted = set()
    for release, group, anchors in candidates:
        if len(claims[group]) != 1 or len(reverse[release]) != 1:
            outcomes["ambiguous_claim"] += 1
            continue
        outcomes["accepted"] += 1
        for provider, external, _node in anchors:
            key = (release, provider, external)
            if key in emitted:
                continue
            emitted.add(key)
            yield MappingRecord(
                record_key=f"{release}:{provider}:{external}",
                ids={"aniliberty": (release,), provider: (external,)},
                evidence_group="aniliberty-native",
                weight=85,
            )
    logging.info("AniLiberty matching outcomes: %s", dict(sorted(outcomes.items())))


from contextlib import closing
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.collectors._reference_storage import _copy_previous


def write_aniliberty_aliases(
    conn: sqlite3.Connection, snapshot: Path | None, previous_db: Path | None = None
) -> None:
    create_identifier_tables(conn)
    if snapshot is None:
        _copy_previous(conn, previous_db, "aniliberty")
        return
    from anime_mapping_db.native_ids import positive_id

    rows = json.loads(snapshot.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO identifier_aliases VALUES (?, ?, ?, ?, ?, ?)",
        (
            (
                "aniliberty_slug",
                row["slug"],
                "aniliberty",
                row["id"],
                "current",
                "aniliberty",
            )
            for row in rows
            if slug_id(row.get("slug")) and positive_id(row.get("id"))
        ),
    )


# Separate opt-in dataset. Keep the existing release catalogue independent.
FRANCHISES_URL = "https://api.anilibria.app/api/v1/anime/franchises"
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _uuid(value):
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise ValueError("Invalid AniLiberty UUID")
    return value


def project_franchise(item):
    native = _uuid(item["id"])
    members = item.get("franchise_releases")
    if not isinstance(members, list):
        raise ValueError("Missing AniLiberty franchise membership")
    row = {
        "id": native,
        "title_names": [],
        "entity_names": project_names(
            item, (("name", "ru", "primary"), ("name_english", "und", "alias"))
        ),
    }
    seen = set()
    for member in members:
        if not isinstance(member, dict) or _uuid(member["franchise_id"]) != native:
            raise ValueError("AniLiberty franchise member parent mismatch")
        release = _id(member.get("release_id"))
        order = member.get("sort_order")
        membership = _uuid(member.get("id"))
        if (
            release is None
            or membership in seen
            or type(order) is not int
            or not 1 <= order <= 100000
        ):
            raise ValueError("Invalid AniLiberty franchise member")
        seen.add(membership)
        related(
            row,
            "aniliberty",
            release,
            "has_member",
            "franchise_releases.release_id",
            position=order,
            membership=("aniliberty_franchise_membership", membership),
        )
    return row


def fetch_franchise_titles(client, url, previous=None, target=None):
    if (
        url != FRANCHISES_URL
        or os.environ.get("MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED")
        != "1"
    ):
        raise ValueError(
            "AniLiberty franchise collection requires confirmed permission"
        )
    reader = PublicReader(
        client, "titles_aniliberty_franchises", "https://api.anilibria.app"
    )
    listing = reader.get(
        url + "?" + urlencode({"include": "id"}), accept="application/json"
    ).json()
    if not isinstance(listing, list) or not listing:
        raise ValueError("Empty AniLiberty franchise catalogue")
    ids = [_uuid(item["id"]) for item in listing]
    if (
        len(set(ids)) != len(ids)
        or len(ids) > reader.paced.policy.max_requests - reader.paced.requests
    ):
        raise ValueError("Duplicate franchise IDs or collection budget exceeded")
    fields = "id,name,name_english,franchise_releases.id,franchise_releases.franchise_id,franchise_releases.release_id,franchise_releases.sort_order"
    rows = []
    for native in sorted(ids):
        detail = reader.get(
            url + "/" + native + "?" + urlencode({"include": fields}),
            accept="application/json",
        ).json()
        row = project_franchise(detail)
        if row["id"] != native:
            raise ValueError("AniLiberty franchise detail identity mismatch")
        rows.append(row)
    if not any(row.get("work_relations") for row in rows):
        raise ValueError("No explicit AniLiberty franchise membership")
    return rows
