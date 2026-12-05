"""Count collected native IDs before the offline mapping graph is built."""

from __future__ import annotations

import json
from collections import defaultdict, Counter
from pathlib import Path

from anime_mapping_db.collectors.malsync_authorized import PROVIDERS
from anime_mapping_db.native_ids import ANCHORS, positive_id
from anime_mapping_db.config.title_catalogue_specs import CATALOGUES

_NATIVE = {
    *CATALOGUES,
    *PROVIDERS,
    "aniliberty",
    "anime365",
    "docchi",
    "animelib",
    "adkami",
    "aniyan",
    "anidream",
    "aninexus",
    "yummyani",
    "annict_api",
    "animeon",
    "kodik_materials",
    "allanime",
}


def catalogue_stats(importer: str, path: Path | None) -> dict | None:
    if importer not in _NATIVE or path is None:
        return None
    rows = json.loads(path.read_text(encoding="utf-8"))
    # Snapshots are already projected and validated by their collectors.
    if not isinstance(rows, list):
        raise ValueError("Expected native ID snapshot")
    anchor_providers = (*ANCHORS, "kitsu") if importer in PROVIDERS else ANCHORS
    if importer == "titles_animezone":
        anchor_providers = (*ANCHORS, "anidb", "kitsu")
    anchors: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        native = row["id"]
        if not isinstance(native, str) or not native:
            raise ValueError("Invalid native snapshot ID")
        anchors[native].update(
            provider for provider in anchor_providers if positive_id(row.get(provider))
        )
    if importer == "titles_animezone":
        from anime_mapping_db.catalogue_quality import animezone_admitted

        for row in rows:
            native = row["id"]
            anchors[native].clear()
            if animezone_admitted(row):
                refs = row.get("external_references", {})
                anchors[native].update(
                    provider
                    for provider in anchor_providers
                    if any(positive_id(v) for v in refs.get(provider, []))
                )
    with_id = sum(bool(values) for values in anchors.values())
    extra = {}
    if importer in {
        "titles_anilist",
        "titles_anisearch",
        "titles_simkl",
        "titles_tmdb_movie",
        "titles_tmdb_tv",
    }:
        extra["coverage_basis"] = "known_id_enrichment"
    if importer == "titles_animezone":
        from anime_mapping_db.catalogue_quality import animezone_admitted

        confirmed = [row for row in rows if animezone_admitted(row)]
        readable = sum(
            isinstance(row.get("catalogue_scope"), dict)
            and row["catalogue_scope"].get("kind") == "READABLE"
            and row["catalogue_scope"].get("typename") == "SerieReadable"
            for row in rows
        )
        extra["coverage_basis"] = "mixed_media_scope_validation"
        extra["observed_candidates"] = len(anchors)
        extra["admitted_anime_ids"] = len(confirmed)
        extra["confirmed_readable_ids"] = readable
        extra["unverified_scope_ids"] = len(anchors) - len(confirmed) - readable
    if importer == "titles_voiranime":
        extra["coverage_basis"] = "observed_paginated_catalogue"
        extra["details_collected"] = sum(bool(r.get("detail_checked_at")) for r in rows)
        checkpoints = [
            r["_voiranime_discovery_checkpoint"]
            for r in rows
            if "_voiranime_discovery_checkpoint" in r
        ]
        if (
            len(checkpoints) == 1
            and isinstance(checkpoints[0], dict)
            and type(checkpoints[0].get("page")) is int
        ):
            extra["discovery_page"] = checkpoints[0]["page"]
    if importer == "animeon":
        from anime_mapping_db.collectors.animeon import REFERENCE_SCOPES

        extra = {
            "details_collected": sum(row.get("detail_status") == "ok" for row in rows),
            "reference_counts": {
                provider: sum(bool(row.get(provider)) for row in rows)
                for provider in REFERENCE_SCOPES
            },
        }
    if importer in {"titles_onwave", "titles_animevost"}:
        extra["details_collected"] = sum(
            bool(row.get("detail_checked_at")) for row in rows
        )
    if importer == "titles_bsto":
        extra["season_ids"] = len(
            {
                v
                for row in rows
                for v in row.get("external_references", {}).get("bsto_season", [])
            }
        )
    if any(row.get("work_relations") for row in rows):
        extra["work_relation_counts"] = dict(
            sorted(
                Counter(
                    claim["relation"]
                    for row in rows
                    for claim in row.get("work_relations", [])
                ).items()
            )
        )
    # Name coverage counts native records, independently of mapping edges.
    named = {
        row["id"]
        for row in rows
        if any(
            isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"].strip()
            for c in (
                row.get("title_names")
                if isinstance(row.get("title_names"), list)
                else []
            )
        )
    }
    if importer == "titles_animezone":
        named = {row["id"] for row in rows if animezone_admitted(row)}
    return {
        **extra,
        "named_native_ids": len(named),
        "rows": len(rows),
        "native_ids": len(anchors),
        "with_external_id": with_id,
        "without_external_id": len(anchors) - with_id,
        "with_anchor_by_namespace": {
            provider: sum(provider in values for values in anchors.values())
            for provider in anchor_providers
        },
    }


def shrink_reason(previous: dict | None, fresh: dict | None) -> str | None:
    """Flag a loss exceeding 5% in native or externally anchored ID counts."""
    if previous is None or fresh is None:
        return None
    losses = []
    for key in ("native_ids", "with_external_id"):
        before = previous[key]
        after = fresh[key]
        if before and after * 100 < before * 95:
            losses.append(f"{key}: {before} -> {after}")
    return "Catalogue shrink over 5%: " + "; ".join(losses) if losses else None
