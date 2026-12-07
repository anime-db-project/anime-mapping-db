"""Prepublication invariants and comparable regression diagnostics.

Hard failures describe broken storage/identity invariants. Coverage, size
and timing changes are diagnostic warnings: scope corrections, legitimate
splits and changes in upstream coverage can all be intentional.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import statistics
import tempfile
import time

import zstandard as zstd

from anime_mapping_db import MappingResolver, TitleNameResolver, AnchorResolver
from anime_mapping_db.pipeline.release import sha256_file
from anime_mapping_db.storage.distribution import assert_no_matching_facts
from anime_mapping_db.work_catalogue import FORMATS


def _open(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def _has(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('table','view')",
            (name,),
        ).fetchone()
        is not None
    )


def _graph(conn):
    members = {}
    groups = defaultdict(set)
    providers = defaultdict(set)
    errors = []
    for provider, external, anchor in conn.execute("""
        SELECT n.provider,n.external_id,e.anchor_id
        FROM nodes n LEFT JOIN entity_nodes en ON en.node_id=n.id
        LEFT JOIN entities e USING(entity_id)
    """):
        if anchor is None:
            errors.append("graph_node_without_anchor")
            continue
        identity = (provider, external)
        if identity in members:
            errors.append("duplicate_graph_identity")
        members[identity] = anchor
        groups[anchor].add(identity)
        if provider in providers[anchor]:
            errors.append("duplicate_namespace_in_amdb_group")
        providers[anchor].add(provider)
    redirects = dict(
        conn.execute("SELECT old_anchor_id,anchor_id FROM anchor_redirects")
    )
    if any(
        old in groups or target not in groups or old == target
        for old, target in redirects.items()
    ):
        errors.append("invalid_anchor_redirect")
    if len(groups) != conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]:
        errors.append("empty_amdb_group")
    high = conn.execute(
        "SELECT value FROM metadata WHERE key='anchor_high_watermark'"
    ).fetchone()
    high = int(high[0]) if high else max([0, *groups, *redirects])
    if high < max([0, *groups, *redirects]):
        errors.append("invalid_anchor_high_watermark")
    return members, groups, redirects, high, sorted(set(errors))


def _registry_counts(conn):
    if all(
        _has(conn, x)
        for x in (
            "metadata_catalogue_identity_sets",
            "metadata_catalogue_members",
            "metadata_dataset_dictionary",
        )
    ):
        return dict(
            conn.execute("""
            WITH sizes AS (
                SELECT set_id,COUNT(*) n FROM metadata_catalogue_identity_sets GROUP BY set_id
            )
            SELECT d.name,SUM(s.n) FROM sizes s JOIN metadata_catalogue_members m USING(set_id)
            JOIN metadata_dataset_dictionary d ON d.id=m.dataset_id GROUP BY d.name
        """)
        )
    if _has(conn, "title_catalogue_ids"):
        return dict(
            conn.execute(
                "SELECT dataset,COUNT(*) FROM title_catalogue_ids GROUP BY dataset"
            )
        )
    return {}


def _audit_boundary(conn):
    errors = []
    try:
        assert_no_matching_facts(conn)
    except RuntimeError:
        errors.append("descriptive_matching_inputs_persisted")
    if _has(conn, "work_formats"):
        actual = {
            x[0] for x in conn.execute("SELECT DISTINCT format FROM work_formats")
        }
        if not actual <= FORMATS:
            errors.append("invalid_work_format")
    return errors


def _benchmark(previous, current, shared, anchors, samples):
    if not samples or not shared:
        return {}
    rng = random.Random(20261208)
    identities = rng.sample(sorted(shared), min(samples, len(shared)))
    anchor_sample = rng.sample(sorted(anchors), min(samples, len(anchors)))
    results = {}
    for name, cls, lookup, items in (
        ("mapping", MappingResolver, lambda r, x: r.resolve(dict([x])), identities),
        ("names", TitleNameResolver, lambda r, x: r.names(*x), identities),
        ("anchor", AnchorResolver, lambda r, x: r.ids_for(x), anchor_sample),
    ):
        if not items:
            continue
        a, b = cls(previous), cls(current)
        times = [[], []]
        resolvers = (a, b)
        # Warm both databases, alternate call order on identical inputs.
        for item in items[:20]:
            lookup(a, item)
            lookup(b, item)
        for round_index in range(2):
            for i, item in enumerate(items):
                order = (0, 1) if (round_index + i) % 2 == 0 else (1, 0)
                for index in order:
                    start = time.perf_counter_ns()
                    lookup(resolvers[index], item)
                    times[index].append((time.perf_counter_ns() - start) / 1_000_000)

        def metrics(values):
            values = sorted(values)
            return {
                "median_ms": round(statistics.median(values), 4),
                "p95_ms": round(values[round(0.95 * (len(values) - 1))], 4),
            }

        old, new = map(metrics, times)
        results[name] = {
            "sampled": len(items),
            "previous": old,
            "current": new,
            "median_ratio": round(new["median_ms"] / max(old["median_ms"], 0.0001), 3),
        }
    return results


def assess(
    current,
    previous=None,
    *,
    manifest=None,
    old_manifest=None,
    samples=100,
    enforce_boundary=True,
):
    errors = []
    warnings = []
    with closing(_open(current)) as c:
        members, groups, redirects, high, issues = _graph(c)
        errors.extend(issues)
        if enforce_boundary:
            errors.extend(_audit_boundary(c))
        if _has(c, "metadata_catalogue_identity_sets") and _has(c, "graph_node_ids"):
            missing = c.execute("""
                SELECT COUNT(*) FROM graph_node_ids g
                LEFT JOIN metadata_catalogue_identity_sets s ON s.identity_id=g.id
                WHERE s.identity_id IS NULL
            """).fetchone()[0]
            if missing:
                warnings.append(
                    {"kind": "graph_ids_without_source_membership", "count": missing}
                )
        coverage = _registry_counts(c)
    result = {
        "version": 1,
        "errors": errors,
        "warnings": warnings,
        "graph_ids": len(members),
        "amdb_groups": len(groups),
    }
    if previous is None:
        return result
    with closing(_open(previous)) as c:
        old_members, old_groups, old_redirects, old_high, _ = _graph(c)
        old_coverage = _registry_counts(c)
    if high < old_high:
        errors.append("anchor_high_watermark_decreased")
    if any(anchor <= old_high and anchor not in old_groups for anchor in groups):
        errors.append("retired_or_previously_allocated_anchor_reused")
    if any(
        not (groups[anchor] & old_groups[anchor])
        for anchor in groups.keys() & old_groups.keys()
    ):
        errors.append("anchor_reassigned_without_identity_overlap")
    shared = members.keys() & old_members.keys()
    removed = old_members.keys() - members.keys()
    added = members.keys() - old_members.keys()
    former = defaultdict(set)
    for identity in shared:
        former[old_members[identity]].add(members[identity])
    retired_with_members = [
        a for a in former if a not in groups and redirects.get(a) not in former[a]
    ]
    if retired_with_members:
        warnings.append(
            {
                "kind": "previous_anchor_without_redirect_despite_surviving_members",
                "count": len(retired_with_members),
            }
        )
    old_provider = Counter(p for p, _ in old_members)
    lost_provider = Counter(p for p, _ in removed)
    new_provider = Counter(p for p, _ in added)
    losses = {
        p: {"removed": n, "added": new_provider[p], "previous": old_provider[p]}
        for p, n in sorted(lost_provider.items())
    }
    if any(v["removed"] > max(10, v["previous"] * 0.05) for v in losses.values()):
        warnings.append(
            {
                "kind": "graph_namespace_identity_loss",
                "threshold": "more than 5% and 10 IDs",
            }
        )
    coverage_losses = {
        name: {"previous": count, "current": coverage.get(name, 0)}
        for name, count in old_coverage.items()
        if coverage.get(name, 0) < count * 0.95 and count - coverage.get(name, 0) > 10
    }
    if coverage_losses:
        warnings.append(
            {"kind": "source_membership_shrink", "datasets": coverage_losses}
        )
    result.update(
        {
            "added_graph_ids": len(added),
            "removed_graph_ids": len(removed),
            "removed_by_namespace": losses,
            "changed_shared_anchor_assignments": sum(
                members[x] != old_members[x] for x in shared
            ),
            "split_old_groups": sum(len(v) > 1 for v in former.values()),
            "retired_groups_without_members": len(old_groups.keys() - former.keys()),
        }
    )
    old_asset = (old_manifest or {}).get("assets", {}).get("runtime_zstd", {})
    new_asset = (manifest or {}).get("assets", {}).get("runtime_zstd", {})
    if old_asset.get("size") and new_asset.get("size"):
        ratio = new_asset["size"] / old_asset["size"]
        result["compressed_size_ratio"] = round(ratio, 4)
        if ratio > 1.10:
            warnings.append(
                {
                    "kind": "runtime_size_growth",
                    "ratio": round(ratio, 4),
                    "threshold": 1.10,
                }
            )
    perf = _benchmark(
        previous, current, shared, old_groups.keys() & groups.keys(), samples
    )
    result["same_runner_benchmark"] = perf
    for name, metric in perf.items():
        if metric["median_ratio"] > 1.5:
            warnings.append(
                {
                    "kind": "lookup_latency_growth",
                    "operation": name,
                    "ratio": metric["median_ratio"],
                    "threshold": 1.5,
                }
            )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--previous-compressed", type=Path, required=True)
    parser.add_argument("--previous-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    expected = manifest["assets"]["runtime"]["sha256"]
    if sha256_file(args.runtime) != expected:
        raise SystemExit("Current runtime checksum mismatch")
    with tempfile.TemporaryDirectory() as tmp:
        old = None
        previous = {}
        if args.previous_manifest.is_file():
            previous = json.loads(args.previous_manifest.read_text())
            if (
                sha256_file(args.previous_compressed)
                != previous["assets"]["runtime_zstd"]["sha256"]
            ):
                raise SystemExit("Previous runtime checksum mismatch")
            old = Path(tmp) / "previous.db"
            with args.previous_compressed.open("rb") as src, old.open("wb") as dst:
                zstd.ZstdDecompressor().copy_stream(src, dst)
            if sha256_file(old) != previous["assets"]["runtime"]["sha256"]:
                raise SystemExit("Previous uncompressed runtime checksum mismatch")
        result = assess(args.runtime, old, manifest=manifest, old_manifest=previous)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    if result["errors"]:
        raise SystemExit("Prepublication identity or data-boundary validation failed")


if __name__ == "__main__":
    main()
