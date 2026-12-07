"""Create human-readable release notes and a machine-readable coverage report."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from anime_mapping_db.ambiguity import ambiguity_summary
from anime_mapping_db.reporting.markdown import (
    HARDWARE_NOTE,
    details_start,
    details_end,
)
from anime_mapping_db.storage.paired_evidence import open_evidence


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def dataset_quality(conn):
    """Runtime dataset membership is not graph-edge evidence.

    Exclusive membership is descriptive, not a counterfactual measure of
    whether removing a dataset would disconnect the mapping graph.
    """
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
        )
    }
    result = {}
    packed_catalogue = {
        "metadata_catalogue_identity_sets",
        "metadata_catalogue_members",
        "metadata_dataset_dictionary",
        "graph_node_ids",
    } <= tables
    if packed_catalogue:
        # Compact v66+ runtime shares membership sets. Aggregate numeric IDs
        # before expanding them, avoiding repeated dictionary/view joins.
        for name, count, exclusive, graph in conn.execute("""
            WITH sizes AS (
                SELECT p.set_id, COUNT(*) AS n, COUNT(g.id) AS graph
                FROM metadata_catalogue_identity_sets p
                LEFT JOIN graph_node_ids g ON g.id=p.identity_id
                GROUP BY p.set_id
            ), cardinality AS (
                SELECT set_id,COUNT(*) AS n FROM metadata_catalogue_members GROUP BY set_id
            )
            SELECT d.name,SUM(s.n),SUM(CASE WHEN c.n=1 THEN s.n ELSE 0 END),SUM(s.graph)
            FROM sizes s JOIN cardinality c USING(set_id)
            JOIN metadata_catalogue_members m USING(set_id)
            JOIN metadata_dataset_dictionary d ON d.id=m.dataset_id
            GROUP BY d.name
        """):
            result[name] = dict(
                registry_ids=count,
                exclusive_registry_ids=exclusive,
                graph_member_ids=graph,
            )
    elif "title_catalogue_ids" in tables:
        for name, count in conn.execute(
            "SELECT dataset,COUNT(*) FROM title_catalogue_ids GROUP BY dataset"
        ):
            result[name] = {"registry_ids": count}
        for name, count in conn.execute(
            """SELECT dataset,COUNT(*) FROM (
                   SELECT MIN(dataset) AS dataset FROM title_catalogue_ids
                   GROUP BY provider,external_id HAVING COUNT(*)=1
               ) GROUP BY dataset"""
        ):
            result.setdefault(name, {})["exclusive_registry_ids"] = count
        if "nodes" in tables:
            for name, count in conn.execute(
                """SELECT c.dataset,COUNT(*) FROM title_catalogue_ids c
                   JOIN nodes n ON n.provider=c.provider AND n.external_id=c.external_id
                   GROUP BY c.dataset"""
            ):
                result.setdefault(name, {})["graph_member_ids"] = count
    # "Mapped" follows identifier_status: multi-member AMDB group and
    # no directional conflict on the source identity. It is not a native
    # catalogue-only coverage percentage or a proof of independent origin.
    status_available = {
        "entity_nodes",
        "conflicts",
        "nodes",
        "title_catalogue_ids",
    } <= tables
    if status_available:
        if packed_catalogue:
            graph_status_sql = """
                WITH multi AS (
                    SELECT entity_id FROM entity_nodes GROUP BY entity_id HAVING COUNT(*)>1
                ), flagged AS (
                    SELECT DISTINCT source_node FROM conflicts
                ), state AS (
                    SELECT p.set_id,
                        SUM(CASE WHEN f.source_node IS NULL AND m.entity_id IS NOT NULL THEN 1 ELSE 0 END) AS mapped,
                        SUM(CASE WHEN f.source_node IS NOT NULL THEN 1 ELSE 0 END) AS conflicting
                    FROM metadata_catalogue_identity_sets p
                    JOIN graph_node_ids g ON g.id=p.identity_id
                    LEFT JOIN entity_nodes en ON en.node_id=g.id
                    LEFT JOIN multi m ON m.entity_id=en.entity_id
                    LEFT JOIN flagged f ON f.source_node=g.id
                    GROUP BY p.set_id
                )
                SELECT d.name,SUM(s.mapped),SUM(s.conflicting) FROM state s
                JOIN metadata_catalogue_members m USING(set_id)
                JOIN metadata_dataset_dictionary d ON d.id=m.dataset_id
                GROUP BY d.name
            """
        else:
            graph_status_sql = """
                WITH multi AS (
                    SELECT entity_id FROM entity_nodes GROUP BY entity_id HAVING COUNT(*)>1
                ), flagged AS (
                    SELECT DISTINCT source_node FROM conflicts
                )
                SELECT c.dataset,
                    SUM(CASE WHEN f.source_node IS NULL AND m.entity_id IS NOT NULL THEN 1 ELSE 0 END),
                    SUM(CASE WHEN f.source_node IS NOT NULL THEN 1 ELSE 0 END)
                FROM title_catalogue_ids c JOIN nodes n USING(provider,external_id)
                LEFT JOIN entity_nodes en ON en.node_id=n.id
                LEFT JOIN multi m ON m.entity_id=en.entity_id
                LEFT JOIN flagged f ON f.source_node=n.id GROUP BY c.dataset
            """
        for name, mapped, conflicting in conn.execute(graph_status_sql):
            result.setdefault(name, {}).update(
                mapped_ids=mapped, conflicting_ids=conflicting
            )
    if {"title_names_packed", "metadata_claim_dictionary"} <= tables:
        name_query = """
            SELECT dataset,COUNT(*),SUM(claims) FROM (
                SELECT c.dataset,p.identity_id,COUNT(*) AS claims
                FROM title_names_packed p JOIN metadata_claim_dictionary c ON c.id=p.claim_id
                GROUP BY p.identity_id,c.dataset
            ) GROUP BY dataset
        """
    elif "title_names" in tables:
        name_query = """
            SELECT dataset,COUNT(*),SUM(claims) FROM (
                SELECT dataset,provider,external_id,COUNT(*) AS claims
                FROM title_names GROUP BY dataset,provider,external_id
            ) GROUP BY dataset
        """
    else:
        name_query = None
    if name_query:
        for name, named, claims in conn.execute(name_query):
            result.setdefault(name, {}).update(named_ids=named, name_claims=claims)
    if {"title_catalogue_references_packed", "metadata_dataset_dictionary"} <= tables:
        ref_query = """
            SELECT d.name,COUNT(*) FROM title_catalogue_references_packed p
            JOIN metadata_dataset_dictionary d ON d.id=p.dataset_id GROUP BY d.name
        """
    elif "title_catalogue_references" in tables:
        ref_query = (
            "SELECT dataset,COUNT(*) FROM title_catalogue_references GROUP BY dataset"
        )
    else:
        ref_query = None
    if ref_query:
        for name, count in conn.execute(ref_query):
            result.setdefault(name, {})["reference_claims"] = count
    fields = (
        "registry_ids",
        "exclusive_registry_ids",
        "graph_member_ids",
        "named_ids",
        "name_claims",
        "reference_claims",
    )
    coverage = {
        name: {field: values.get(field, 0) for field in fields}
        for name, values in sorted(result.items())
    }
    if status_available:
        for name, item in coverage.items():
            item.update(
                mapped_ids=result[name].get("mapped_ids", 0),
                conflicting_ids=result[name].get("conflicting_ids", 0),
            )
            total = item["registry_ids"]
            item["mapped_registry_share"] = (
                round(item["mapped_ids"] / total, 6) if total else None
            )
            item["named_registry_share"] = (
                round(item["named_ids"] / total, 6) if total else None
            )
    return coverage


def build_report(
    manifest: dict,
    runtime: Path,
    evidence: Path,
    previous: dict,
    performance: dict,
    collection: dict | None = None,
) -> dict:
    with closing(_connect(runtime)) as conn:
        groups = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        histogram = dict(
            conn.execute("""
                SELECT members, COUNT(*) FROM (
                    SELECT COUNT(*) AS members FROM entity_nodes GROUP BY entity_id
                ) GROUP BY members ORDER BY members
                """)
        )
        typed = {}
        quality = dataset_quality(conn)
        ambiguity = ambiguity_summary(conn)
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='work_relation_claims'"
        ).fetchone():
            typed["work_relation_counts"] = dict(
                conn.execute(
                    "SELECT relation,COUNT(*) FROM work_relation_claims GROUP BY relation"
                )
            )
            typed["work_resource_count"] = conn.execute(
                "SELECT COUNT(*) FROM work_resource_claims"
            ).fetchone()[0]
            typed["native_franchise_count"] = conn.execute(
                "SELECT COUNT(*) FROM franchises"
            ).fetchone()[0]
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='work_formats'"
        ).fetchone():
            typed["work_format_counts"] = dict(
                conn.execute("SELECT format,COUNT(*) FROM work_formats GROUP BY format")
            )
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='franchise_groups'"
        ).fetchone():
            typed["franchise_group_count"] = conn.execute(
                "SELECT COUNT(*) FROM franchise_groups"
            ).fetchone()[0]
            typed["cross_source_franchise_count"] = conn.execute(
                "SELECT COUNT(*) FROM franchise_groups WHERE source_franchises>=2"
            ).fetchone()[0]
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='title_urls'"
        ).fetchone():
            typed["title_url_claims"] = conn.execute(
                "SELECT COUNT(*) FROM title_urls"
            ).fetchone()[0]
            typed["url_templates"] = conn.execute(
                "SELECT COUNT(*) FROM url_templates"
            ).fetchone()[0]
            typed["url_coverage"] = [
                {"provider": provider, "ids": ids, "urls": urls, "domains": domains}
                for provider, ids, urls, domains in conn.execute(
                    "SELECT provider,COUNT(DISTINCT external_id),COUNT(*),COUNT(DISTINCT host) "
                    "FROM title_url_parts GROUP BY provider ORDER BY provider"
                )
            ]
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='source_links'"
        ).fetchone():
            typed["source_link_count"] = conn.execute(
                "SELECT COUNT(*) FROM source_links"
            ).fetchone()[0]
            typed["source_link_source_count"] = conn.execute(
                "SELECT COUNT(DISTINCT source) FROM source_links"
            ).fetchone()[0]
            typed["source_link_types"] = dict(
                conn.execute(
                    "SELECT link_type,COUNT(*) FROM source_links GROUP BY link_type"
                )
            )
            typed["source_link_basis_counts"] = dict(
                conn.execute("SELECT basis,COUNT(*) FROM source_links GROUP BY basis")
            )
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='manual_title_templates'"
        ).fetchone():
            import re

            typed["source_url_basis_counts"] = dict(
                conn.execute(
                    "SELECT basis,COUNT(*) FROM source_url_catalogue GROUP BY basis"
                )
            )
            typed["template_basis_counts"] = dict(
                conn.execute(
                    "SELECT basis,COUNT(*) FROM url_template_catalogue GROUP BY basis"
                )
            )
            typed["manual_domain_count"] = conn.execute(
                "SELECT COUNT(DISTINCT domain_id) FROM manual_provider_origins WHERE kind<>'candidate'"
            ).fetchone()[0]
            typed["manual_template_count"] = conn.execute(
                "SELECT COUNT(*) FROM manual_url_templates"
            ).fetchone()[0]
            patterns = {}
            for provider, pattern in conn.execute(
                "SELECT DISTINCT provider,id_pattern FROM manual_url_templates"
            ):
                patterns.setdefault(provider, []).append(re.compile(pattern))
            # Potential graph coverage, not verification of the generated page.
            typed["potential_graph_url_ids"] = {
                provider: sum(
                    any(
                        pattern.fullmatch(external_id) for pattern in patterns[provider]
                    )
                    for (external_id,) in conn.execute(
                        "SELECT external_id FROM nodes WHERE provider=?", (provider,)
                    )
                )
                for provider in sorted(patterns)
            }
        try:
            typed["storage_bytes"] = dict(
                conn.execute(
                    "SELECT name,SUM(pgsize) FROM dbstat GROUP BY name "
                    "ORDER BY SUM(pgsize) DESC"
                )
            )
        except sqlite3.OperationalError:
            # dbstat is optional in some SQLite builds.
            pass
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='source_references' AND type IN ('table','view')"
        ).fetchone():
            typed["scoped_references"] = conn.execute(
                "SELECT COUNT(*) FROM source_references"
            ).fetchone()[0]
            typed["reference_counts"] = dict(
                conn.execute(
                    "SELECT target_provider, COUNT(DISTINCT target_id) FROM source_references "
                    "GROUP BY target_provider"
                )
            )
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='identifier_aliases' AND type IN ('table','view')"
        ).fetchone():
            typed["aliases"] = dict(
                conn.execute(
                    "SELECT status, COUNT(*) FROM identifier_aliases GROUP BY status"
                )
            )
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type IN ('table','view')"
        ).fetchone():
            typed["title_names"] = conn.execute(
                "SELECT COUNT(*) FROM title_names"
            ).fetchone()[0]
            typed["distinct_name_texts"] = conn.execute(
                "SELECT COUNT(DISTINCT name) FROM title_names"
            ).fetchone()[0]
            typed["distinct_name_claims_without_provenance"] = conn.execute(
                "SELECT COUNT(*) FROM (SELECT DISTINCT "
                "provider,external_id,language,kind,name FROM title_names)"
            ).fetchone()[0]
            typed["title_languages"] = dict(
                conn.execute(
                    "SELECT language, COUNT(*) FROM title_names GROUP BY language"
                )
            )
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='title_name_language_claims'"
        ).fetchone():
            typed["title_language_basis"] = dict(
                conn.execute(
                    "SELECT language_basis,COUNT(*) FROM title_name_language_claims GROUP BY 1"
                )
            )
            typed["title_source_unknown"] = conn.execute(
                "SELECT COUNT(*) FROM title_name_language_claims WHERE source_language='und'"
            ).fetchone()[0]
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='scoped_anchor_links'"
        ).fetchone():
            typed["scoped_anchor_coverage"] = [
                {
                    "provider": p,
                    "status": status,
                    "ids": ids,
                    "pairs": pairs,
                    "anchors": anchors,
                }
                for p, status, ids, pairs, anchors in conn.execute(
                    "SELECT provider,status,COUNT(DISTINCT external_id),COUNT(*),COUNT(DISTINCT anchor_id) "
                    "FROM scoped_anchor_links GROUP BY provider,status ORDER BY provider,status"
                )
            ]
            typed["scoped_anchor_claims"] = conn.execute(
                "SELECT COUNT(*) FROM scoped_anchor_link_claims"
            ).fetchone()[0]
            typed["scoped_anchor_lineages"] = dict(
                conn.execute(
                    "SELECT lineage,COUNT(*) FROM scoped_anchor_link_claims GROUP BY lineage"
                )
            )
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='identifier_status'"
        ).fetchone():
            typed["registry_ids"] = conn.execute(
                "SELECT COUNT(*) FROM identifier_registry"
            ).fetchone()[0]
            typed["registry_coverage"] = [
                {"provider": p, "status": status, "ids": count, "named_ids": named}
                for p, status, count, named in conn.execute(
                    "SELECT provider,status,COUNT(*),SUM(has_names) "
                    "FROM identifier_status GROUP BY provider,status ORDER BY provider,status"
                )
            ]
            typed["source_name_coverage"] = [
                {
                    "dataset": d,
                    "provider": p,
                    "language": lang,
                    "kind": kind,
                    "claims": count,
                    "named_ids": named,
                }
                for d, p, lang, kind, count, named in conn.execute(
                    "SELECT dataset,provider,language,kind,COUNT(*),COUNT(DISTINCT external_id) "
                    "FROM title_names GROUP BY dataset,provider,language,kind "
                    "ORDER BY dataset,provider,language,kind"
                )
            ]
    with open_evidence(evidence, runtime) as conn:
        # Count each provider ID only once per dataset. Staging DB uses edge_evidence.
        from anime_mapping_db.scoped_links import MOVIE_GROUP, WORLDART_GROUP

        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='evidence_groups'"
        ).fetchone():
            typed["scope_promoted_records"] = dict(
                conn.execute(
                    "SELECT g.name,COUNT(*) FROM records r JOIN evidence_groups g "
                    "ON g.id=r.evidence_group_id WHERE g.name IN (?,?) GROUP BY g.name",
                    (MOVIE_GROUP, WORLDART_GROUP),
                )
            )
        inferred = {}
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='evidence_groups'"
        ).fetchone():
            for dataset, kind, count in conn.execute("""
                SELECT d.name,
                    CASE WHEN g.name='exact-title-names-and-facts' THEN 'names_and_facts'
                    ELSE 'explicit_catalogue' END,
                    COUNT(*)
                FROM records r JOIN datasets d ON d.id=r.dataset_id
                JOIN evidence_groups g ON g.id=r.evidence_group_id
                WHERE g.name='exact-title-names-and-facts'
                   OR g.name LIKE 'independent-catalogue:%'
                GROUP BY 1,2
            """):
                inferred.setdefault(dataset, {})[kind] = count
        by_source: dict[str, dict[str, int]] = {}
        for name, provider, count in conn.execute("""
            WITH membership AS (
                SELECT record_id, a_node AS node_id FROM edge_evidence
                UNION SELECT record_id, b_node FROM edge_evidence
            )
            SELECT d.name, n.provider, COUNT(DISTINCT m.node_id)
            FROM datasets d JOIN records r ON r.dataset_id=d.id
            JOIN membership m ON m.record_id=r.id
            JOIN nodes n ON n.id=m.node_id
            GROUP BY d.name, n.provider
            ORDER BY d.name, n.provider
            """):
            by_source.setdefault(name, {})[provider] = count
    old_providers = previous.get("providers", {})
    old_counts = previous.get("counts", {})
    old_sources = {item["name"]: item for item in previous.get("sources", [])}
    providers = manifest["providers"]
    health = {item["source"]: item for item in (collection or {}).get("sources", [])}
    source_rows = []
    for item in manifest["sources"]:
        old = old_sources.get(item["name"])
        source_rows.append(
            {
                "name": item["name"],
                "distinct_ids": sum(by_source.get(item["name"], {}).values()),
                "ids_by_namespace": by_source.get(item["name"], {}),
                "mapping_evidence_ids": sum(by_source.get(item["name"], {}).values()),
                "runtime_coverage": quality.get(item["name"]),
                "inferred_evidence_records": inferred.get(item["name"], {}),
                "records": item["record_count"],
                "record_delta": (
                    item["record_count"] - old["record_count"] if old else None
                ),
                "snapshot_changed": old is None or item["sha256"] != old["sha256"],
                "downloaded_at": item["downloaded_at"],
                "collection_status": health.get(item["name"], {}).get("status"),
                "collection_mode": health.get(item["name"], {}).get("collection_mode"),
                "collection_interval_hours": health.get(item["name"], {}).get(
                    "collection_interval_hours"
                ),
                "catalogue": health.get(item["name"], {}).get("catalogue"),
            }
        )
    return {
        "ambiguity": ambiguity,
        "release_tag": manifest["release_tag"],
        "typed_identifiers": typed,
        "runtime_dataset_coverage": quality,
        "collection_checked_at": (collection or {}).get("checked_at"),
        "previous_release": previous.get("release_tag"),
        "amdb_groups": groups,
        "total_external_ids": sum(providers.values()),
        "external_ids_delta": (
            sum(providers.values()) - sum(old_providers.values()) if previous else None
        ),
        "namespaces": len(providers),
        "group_size_distribution": histogram,
        "counts": manifest["counts"],
        "count_deltas": {
            key: value - old_counts[key]
            for key, value in manifest["counts"].items()
            if key in old_counts
        },
        "safe_directed_routes": manifest["text_export"]["rows"],
        "safe_directed_routes_delta": (
            manifest["text_export"]["rows"] - previous["text_export"]["rows"]
            if "text_export" in previous
            else None
        ),
        "providers": [
            {
                "namespace": key,
                "ids": providers.get(key, 0),
                "delta": (
                    providers.get(key, 0) - old_providers.get(key, 0)
                    if previous
                    else None
                ),
            }
            for key in sorted(
                providers.keys() | old_providers.keys(),
                key=lambda key: (-providers.get(key, 0), key),
            )
        ],
        "sources": source_rows,
        "collection_sources": list(health.values()),
        "assets": {
            key: {"name": item["name"], "bytes": item["size"]}
            for key, item in manifest["assets"].items()
        },
        "performance": {
            **{
                key: performance[key]
                for key in (
                    "environment",
                    "sampled_ids",
                    "rounds",
                    "median_ms",
                    "mean_ms",
                    "p95_ms",
                    "p99_ms",
                    "lookups_per_second",
                )
            },
            **{
                key: performance[key]
                for key in ("session", "operations", "timing_scope")
                if key in performance
            },
        },
    }


def _delta(value: int | None) -> str:
    return "—" if value is None else f"{value:+,}"


def render(report: dict) -> str:
    counts = report["counts"]
    lines = [
        "## Database overview",
        "",
        f"**{report['amdb_groups']:,} indexed AMDB groups · "
        f"{report['total_external_ids']:,} external IDs · "
        f"{report['namespaces']} namespaces**",
        "",
        "AMDB groups are not a verified count of distinct anime works.",
        "",
        f"Comparison: {report['previous_release'] or 'first release'}.",
        "",
        "| Metric | Value | Change |",
        "| --- | ---: | ---: |",
    ]
    for key, label in (
        ("datasets", "Source datasets"),
        ("accepted_edges", "Accepted edges"),
        ("conflicts", "Ambiguous mapping routes"),
        ("records", "Source records"),
        ("evidence", "Evidence relationships"),
    ):
        lines.append(
            f"| {label} | {counts[key]:,} | {_delta(report['count_deltas'].get(key))} |"
        )
    lines.extend(
        [
            f"| Safe directed routes | {report['safe_directed_routes']:,} | "
            f"{_delta(report['safe_directed_routes_delta'])} |",
            f"| Total external IDs | {report['total_external_ids']:,} | "
            f"{_delta(report['external_ids_delta'])} |",
        ]
    )
    lines.extend(
        [
            "",
            "## Understanding ambiguous mappings",
            "",
            "An ambiguous route means one source ID has multiple accepted candidate IDs in a target namespace. "
            "It is not a count of incorrect titles or duplicate identifiers. Different series/season boundaries, "
            "split seasons, special episodes and compilations can all produce legitimate one-to-many relations. "
            "Stale or inconsistent upstream mappings are also possible. Automatic lookup remains blocked "
            "for ambiguous directions; evidence is preserved.",
        ]
    )
    ambiguity = report.get("ambiguity")
    if ambiguity:
        lines.extend(
            [
                "",
                f"Affected external identifiers: **{ambiguity['affected_identifiers']:,}**. "
                f"Duplicate (provider, ID) node keys: **{ambiguity['duplicate_node_ids']:,}**. "
                "The number of confirmed upstream mapping errors has not been established.",
            ]
        )
        if ambiguity.get("classification_available"):
            labels = {
                "series_scope": "Series / different season buckets",
                "season_split": "Different parts of one season",
                "special_scope": "Special / other episode buckets",
                "episode_scope": "Disjoint episode ranges",
                "movie_scope": "Disjoint movie episode ranges",
                "partial_scope": "Scope evidence present, reason not established",
                "unknown_scope": "No supported scope evidence",
            }
            lines.extend(
                ["", "| Documented scope category | Routes |", "| --- | ---: |"]
            )
            for key, count in ambiguity["categories"].items():
                lines.append(f"| {labels.get(key, key)} | {count:,} |")
            lines.extend(
                [
                    "",
                    f"Scope claims: {ambiguity['claims']:,}. "
                    "A specific category requires explicit evidence for every candidate from one source; "
                    "classification describes scope, not independently verified correctness. "
                    "Categories are mutually exclusive summaries. No unverified duplicate, outdated or incorrect mapping is labelled as such.",
                    "",
                    "Scope evidence sources: "
                    + (", ".join(ambiguity["sources"]) or "none")
                    + ".",
                    "",
                    "| Most frequent ambiguous directions | Routes |",
                    "| --- | ---: |",
                ]
            )
            for row in ambiguity["top_directions"]:
                lines.append(
                    f"| {row['source']} → {row['target']} | {row['routes']:,} |"
                )
    lines.extend(
        [
            "",
            "## AMDB group size distribution",
            "",
            "| IDs in a group | Groups |",
            "| ---: | ---: |",
        ]
    )
    for size, count in report["group_size_distribution"].items():
        lines.append(f"| {size} | {count:,} |")
    lines.extend(
        [
            "",
            "## Coverage by namespace",
            "",
            "| Namespace | IDs | Change |",
            "| --- | ---: | ---: |",
        ]
    )
    for item in report["providers"]:
        lines.append(
            f"| {item['namespace']} | {item['ids']:,} | {_delta(item['delta'])} |"
        )
    typed = report.get("typed_identifiers", {})
    if typed:
        lines.extend(["", "## Scoped identifiers and aliases", ""])
        lines.append(f"Scoped reference rows: {typed.get('scoped_references', 0):,}")
        lines.append(f"Alias rows: {sum(typed.get('aliases', {}).values()):,}")
        if "title_names" in typed:
            lines.append(f"Title name claims: {typed['title_names']:,}")
            if "distinct_name_texts" in typed:
                lines.append(f"Distinct name texts: {typed['distinct_name_texts']:,}")
            if "registry_ids" in typed:
                lines.append(
                    f"Distinct IDs in the full registry: {typed['registry_ids']:,}"
                )
            if "title_language_basis" in typed:
                lines.append(
                    f"Source-unlabelled claims: {typed['title_source_unknown']:,}; inferred labels remain distinguishable from reported language."
                )
                lines.extend(["", "| Language basis | Claims |", "| --- | ---: |"])
                for basis, count in sorted(typed["title_language_basis"].items()):
                    lines.append(f"| {basis} | {count:,} |")
            lines.extend(["", "| Language | Name claims |", "| --- | ---: |"])
            for language, count in sorted(typed.get("title_languages", {}).items()):
                lines.append(f"| {language} | {count:,} |")
        lines.extend(["", "| Namespace | Distinct reference IDs |", "| --- | ---: |"])
        for namespace, count in sorted(typed.get("reference_counts", {}).items()):
            lines.append(f"| {namespace} | {count:,} |")
    if "registry_coverage" in typed:
        lines.extend(
            [
                "",
                "### Complete identifier inventory",
                "",
                "| Namespace | Registry IDs | Mapped | IDs with ambiguous routes | Other statuses |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        inventory = {}
        for row in typed["registry_coverage"]:
            inventory.setdefault(row["provider"], {})[row["status"]] = row["ids"]
        for provider, counts in sorted(inventory.items()):
            total = sum(counts.values())
            mapped = counts.get("mapped", 0)
            conflicting = counts.get("conflicting", 0)
            lines.append(
                f"| {provider} | {total:,} | {mapped:,} | {conflicting:,} | {total - mapped - conflicting:,} |"
            )
    if "scoped_anchor_coverage" in typed:
        lines.extend(
            [
                "",
                "## Scoped AMDB lookup coverage",
                "",
                f"Scoped anchor claims: {typed['scoped_anchor_claims']:,}. "
                "These are associations, not equivalence edges. Corroboration counts distinct source lineages, not independent votes from translations.",
                "",
                "| Namespace | Status | Distinct IDs | Anchor pairs |",
                "| --- | --- | ---: | ---: |",
            ]
        )
        for row in typed["scoped_anchor_coverage"]:
            lines.append(
                f"| {row['provider']} | {row['status']} | {row['ids']:,} | {row['pairs']:,} |"
            )
    if "title_url_claims" in typed:
        lines.extend(
            [
                "",
                "## Title and source URLs",
                "",
                f"URL claims: {typed['title_url_claims']:,}; shared templates: {typed['url_templates']:,}.",
                "Observed title URL claims remain separate from curated origins. Templates never create mapping edges.",
                "",
                "| Namespace | IDs with links | URL claims | Domains |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for entry in typed["url_coverage"]:
            lines.append(
                f"| {entry['provider']} | {entry['ids']:,} | {entry['urls']:,} | {entry['domains']:,} |"
            )
        if "source_url_basis_counts" in typed:
            lines.extend(["", "### Curated and automatically discovered URLs", ""])
            lines.append(
                f"Curated domains: {typed['manual_domain_count']:,}; curated templates: {typed['manual_template_count']:,}."
            )
            for field, label in (
                ("source_url_basis_counts", "Source origins"),
                ("template_basis_counts", "Templates"),
            ):
                counts = typed[field]
                lines.append(
                    f"{label}: "
                    + ", ".join(
                        f"{key} {counts.get(key, 0):,}"
                        for key in ("manual", "automatic", "hybrid")
                    )
                    + "."
                )
            lines.append(
                f"Potential graph IDs matching curated templates: {sum(typed['potential_graph_url_ids'].values()):,}. "
                "This includes IDs with observed links; generated URLs are not verified observations."
            )
    if typed.get("storage_bytes"):
        lines.extend(
            ["", "## Largest SQLite objects", "", "| Object | MiB |", "| --- | ---: |"]
        )
        for name, size in list(typed["storage_bytes"].items())[:10]:
            lines.append(f"| `{name}` | {size / 1048576:.2f} |")
    lines.extend(
        [
            "",
            "## Source contributions",
            "",
            "Mapping-evidence IDs are counted from edge evidence, not all collected IDs. Totals overlap and are not additive.",
            "",
            "| Dataset | Evidence IDs | Records | Record change | Snapshot | Collection | Mode |",
            "| --- | ---: | ---: | ---: | --- | --- | --- |",
        ]
    )
    for item in report["sources"]:
        status = "changed" if item["snapshot_changed"] else "unchanged"
        lines.append(
            f"| {item['name']} | {item['distinct_ids']:,} | "
            f"{item['records']:,} | {_delta(item['record_delta'])} | {status} | "
            f"{item['collection_status'] or '—'} | "
            f"{item.get('collection_mode') or '—'} |"
        )
    inferred_rows = [
        item for item in report["sources"] if item.get("inferred_evidence_records")
    ]
    if inferred_rows:
        lines.extend(
            [
                "",
                "### Recomputed catalogue inference",
                "",
                "These are generated evidence records, not counts of accepted graph edges or unique titles.",
                "",
                "| Dataset | Exact names + facts | Explicit catalogue references |",
                "| --- | ---: | ---: |",
            ]
        )
        for item in inferred_rows:
            counts = item["inferred_evidence_records"]
            lines.append(
                f"| {item['name']} | {counts.get('names_and_facts', 0):,} | {counts.get('explicit_catalogue', 0):,} |"
            )
    if report.get("runtime_dataset_coverage"):
        lines.extend(
            [
                "",
                "### Runtime dataset coverage",
                "",
                "Registry membership includes identifiers, names and scoped references. Mapped IDs belong to a multi-member AMDB group without a recorded source-side conflict; this is not a native catalogue-only coverage rate. Exclusive IDs appear under only one runtime dataset; this is not a measure of graph impact.",
                "",
                "| Dataset | Registry IDs | Graph members | Mapped | Conflicting | Exclusive IDs | Named IDs | Name claims | Reference claims |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for name, item in report["runtime_dataset_coverage"].items():
            lines.append(
                f"| {name} | {item['registry_ids']:,} | {item['graph_member_ids']:,} | "
                f"{format(item['mapped_ids'], ',') if 'mapped_ids' in item else '—'} | "
                f"{format(item['conflicting_ids'], ',') if 'conflicting_ids' in item else '—'} | "
                f"{item['exclusive_registry_ids']:,} | {item['named_ids']:,} | "
                f"{item['name_claims']:,} | {item['reference_claims']:,} |"
            )
    if report.get("collection_sources"):
        lines.extend(
            [
                "",
                "## Collection health and native catalogue coverage",
                "",
                "Collected IDs are not necessarily accepted mappings. Known-ID enrichment is not a complete provider catalogue.",
                "",
                "| Source | Status | Native IDs | With external ID | Without external ID | Collection (s) |",
                "| --- | --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for item in report["collection_sources"]:
            metrics = item.get("catalogue") or {}
            lines.append(
                f"| {item['source']} | {item['status']} | "
                f"{metrics.get('native_ids', '—')} | "
                f"{metrics.get('with_external_id', '—')} | "
                f"{metrics.get('without_external_id', '—')} | "
                f"{item.get('duration_seconds', '—')} |"
            )
        for item in report["collection_sources"]:
            if item.get("partial_snapshot"):
                lines.append(
                    f"\n- {item['source']}: interrupted incremental snapshot; validated progress retained."
                )
            if (item.get("catalogue") or {}).get(
                "coverage_basis"
            ) == "known_id_enrichment":
                lines.append(
                    f"\n- {item['source']}: known-ID enrichment, not a complete source inventory."
                )
            if (item.get("catalogue") or {}).get(
                "coverage_basis"
            ) == "observed_paginated_catalogue":
                page = item["catalogue"].get("discovery_page")
                checkpoint = f"; last verified page {page}" if page else ""
                lines.append(
                    f"\n- {item['source']}: cumulative observed cards, not a deletion-authoritative inventory{checkpoint}."
                )
            quality = item.get("catalogue") or {}
            if quality.get("coverage_basis") == "mixed_media_scope_validation":
                lines.append(
                    f"\n- {item['source']}: {quality['observed_candidates']} observed mixed-media candidates; "
                    f"{quality['admitted_anime_ids']} admitted anime IDs, {quality['confirmed_readable_ids']} readable, "
                    f"{quality['unverified_scope_ids']} unverified. Only admitted anime enter runtime."
                )
            if failure := item.get("failure"):
                http = (
                    f" (HTTP {failure['http_status']})"
                    if failure.get("http_status")
                    else ""
                )
                lines.append(
                    f"\n- {item['source']}: {failure['reason']}{http} [{item['status']}]."
                )
            if item.get("shrink_warning"):
                lines.append(
                    f"\n- {item['source']}: {item['shrink_warning']} ({item['status']})."
                )
    lines.extend(["", "## Assets", "", "| File | Size (MiB) |", "| --- | ---: |"])
    for item in report["assets"].values():
        lines.append(f"| {item['name']} | {item['bytes'] / 1048576:.2f} |")
    perf = report["performance"]
    lines.extend(
        [
            "",
            "## Local lookup performance",
            "",
            f"Median **{perf['median_ms']:.3f} ms**, mean {perf['mean_ms']:.3f} ms, "
            f"p95 {perf['p95_ms']:.3f} ms, p99 {perf['p99_ms']:.3f} ms; "
            f"**{perf['lookups_per_second']:,.0f} queries/s**.",
            "",
            f"Warm-cache sequential lookups; {perf['environment']}, "
            f"{perf['sampled_ids']} IDs × {perf['rounds']} rounds. Not API latency.",
            "",
            HARDWARE_NOTE,
            "",
            "Full machine-readable coverage: statistics.json. Provenance: manifest.json. "
            "Verify assets against SHA256SUMS.",
        ]
    )
    if "session" in perf:
        lines.extend(
            [
                "",
                "## Reused read sessions",
                "",
                "Same requests in both modes; every result compared for equality. "
                "Session setup and warmup excluded. Throughput is derived from measured call times.",
                "",
                "| Operation | Mode | Calls | Median (ms) | Mean (ms) | p95 (ms) | p99 (ms) | Calls/s |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        labels = {
            "names": "Title names",
            "search": "Title search",
            "search_language": "Language-filtered search",
            "anchor": "AMDB group",
        }
        for name, entry in [("ID mapping", perf)] + [
            (labels.get(key, key), value)
            for key, value in perf.get("operations", {}).items()
        ]:
            for mode, values in (
                ("Per call", entry),
                ("Open session", entry["session"]),
            ):
                calls = values.get("lookups", entry["sampled_ids"] * entry["rounds"])
                lines.append(
                    f"| {name} | {mode} | {calls:,} | {values['median_ms']:.4f} | "
                    f"{values['mean_ms']:.4f} | {values['p95_ms']:.4f} | "
                    f"{values['p99_ms']:.4f} | {values['lookups_per_second']:,.0f} |"
                )
    if quality := report.get("release_quality"):
        lines.extend(
            [
                "",
                "## Release quality checks",
                "",
                "Structural and identity invariants must pass before publication. Coverage, size and performance changes are diagnostic warnings, not automatic evidence of a defect.",
                "",
                f"Warnings: {len(quality.get('warnings', []))}.",
            ]
        )
        if "added_graph_ids" in quality:
            lines.append(
                f"Graph identity additions: {quality['added_graph_ids']:,}; removals: {quality['removed_graph_ids']:,}."
            )
        for warning in quality.get("warnings", []):
            lines.append("- " + warning["kind"].replace("_", " "))
        if metrics := quality.get("same_runner_benchmark"):
            lines.extend(
                [
                    "",
                    "| Common-input operation | Previous median, ms | Current median, ms | Ratio |",
                    "| --- | ---: | ---: | ---: |",
                ]
            )
            for name, item in metrics.items():
                lines.append(
                    f"| {name} | {item['previous']['median_ms']:.4f} | {item['current']['median_ms']:.4f} | {item['median_ratio']:.3f} |"
                )
    # Overview, downloadable files and measured lookup speed are the most useful
    # release facts; keep all three visible. Long inventories/audits remain folded.
    from re import sub

    visible = {"Database overview", "Assets", "Local lookup performance"}
    collapsed = []
    opened = False
    for line in lines:
        if not line.startswith("## "):
            collapsed.append(line)
            continue
        if opened:
            collapsed.extend(details_end())
            opened = False
        title = line[3:]
        slug = sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
        if title in visible:
            collapsed.extend(["", f'<a id="{slug}"></a>', "", line, ""])
        else:
            collapsed.extend(details_start(title, anchor=slug))
            opened = True
    if opened:
        collapsed.extend(details_end())
    navigation = [
        "**Sections:** [Overview](#database-overview) · "
        "[Source coverage](#coverage-by-namespace) · "
        "[Ambiguity](#understanding-ambiguous-mappings) · "
        "[Files](#assets) · "
        "[Local speed](#local-lookup-performance) · "
        "[Reused sessions](#reused-read-sessions)",
        "",
        "The main tables stay visible; detailed inventories can be expanded as needed.",
        "",
    ]
    return "\n".join(navigation + collapsed).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in (
        "manifest",
        "runtime",
        "evidence",
        "previous",
        "performance",
        "output",
        "notes",
    ):
        parser.add_argument(f"--{arg}", required=True, type=Path)
    parser.add_argument("--collection", type=Path)
    parser.add_argument("--quality", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    previous = (
        json.loads(args.previous.read_text(encoding="utf-8"))
        if args.previous.exists()
        else {}
    )
    performance = json.loads(args.performance.read_text(encoding="utf-8"))
    collection = (
        json.loads(args.collection.read_text(encoding="utf-8"))
        if args.collection and args.collection.is_file()
        else None
    )
    report = build_report(
        manifest, args.runtime, args.evidence, previous, performance, collection
    )
    if args.quality and args.quality.is_file():
        report["release_quality"] = json.loads(args.quality.read_text(encoding="utf-8"))
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.notes.write_text(render(report), encoding="utf-8")


if __name__ == "__main__":
    main()
