from __future__ import annotations

import argparse
import hashlib
import json
import random
import platform
import sys
import sqlite3
import statistics
import time
from contextlib import closing
from pathlib import Path

from anime_mapping_db import AnchorResolver, MappingResolver, TitleNameResolver


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def _metrics(timings: list[float], sizes: list[int]) -> dict:
    return {
        "lookups": len(timings),
        "lookups_per_second": round(len(timings) * 1000 / max(sum(timings), 1e-9), 1),
        "median_ms": round(statistics.median(timings), 4),
        "mean_ms": round(statistics.fmean(timings), 4),
        "p95_ms": round(percentile(timings, 0.95), 4),
        "p99_ms": round(percentile(timings, 0.99), 4),
        "max_ms": round(max(timings), 4),
        "mean_targets": round(statistics.fmean(sizes), 3),
    }


def compare_modes(resolver, lookup, sample, rounds: int) -> dict:
    """Time identical requests in alternating order; validate every result."""
    if not sample or rounds < 1:
        raise ValueError("Benchmark requires a nonempty sample and positive rounds")
    # The session must use a different instance from the connection-per-call mode.
    session_resolver = type(resolver)(resolver.path)
    timings = [[], []]
    sizes = []
    with session_resolver.session():
        for item in sample[:100]:
            lookup(resolver, item)
            lookup(session_resolver, item)
        for round_index in range(rounds):
            for index, item in enumerate(sample):
                results = [None, None]
                order = (0, 1) if (round_index + index) % 2 == 0 else (1, 0)
                for mode in order:
                    active = resolver if mode == 0 else session_resolver
                    start = time.perf_counter_ns()
                    results[mode] = lookup(active, item)
                    timings[mode].append((time.perf_counter_ns() - start) / 1_000_000)
                if results[0] != results[1]:
                    raise RuntimeError("Session and connection-per-call results differ")
                sizes.append(len(results[0]))
    return {
        "sampled_ids": len(sample),
        "rounds": rounds,
        **_metrics(timings[0], sizes),
        "session": _metrics(timings[1], sizes),
    }


def benchmark(db: Path, samples: int, rounds: int, seed: int) -> dict:
    db = db.resolve()
    if samples < 1 or rounds < 1:
        raise ValueError("Samples and rounds must be positive")
    rng = random.Random(seed)

    def choose(rows):
        reservoir = []
        for index, row in enumerate(rows):
            if index < samples:
                reservoir.append(row)
            else:
                position = rng.randrange(index + 1)
                if position < samples:
                    reservoir[position] = row
        return reservoir

    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT n.provider, n.external_id
            FROM nodes AS n
            JOIN (
                SELECT a_node AS node_id FROM edges WHERE status='accepted'
                UNION
                SELECT b_node AS node_id FROM edges WHERE status='accepted'
            ) AS used ON used.node_id=n.id
            ORDER BY n.provider, n.external_id
            """
        )
        sample = choose(rows)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
        names = []
        if "title_names" in tables:
            # Sample title claims directly, including metadata-only IDs. Stable order.
            names = choose(
                conn.execute(
                    "SELECT provider, external_id, language, name FROM title_names "
                    "GROUP BY provider, external_id, language, name "
                    "ORDER BY provider, external_id, language, name"
                )
            )
        anchors = (
            choose(conn.execute("SELECT anchor_id FROM entities ORDER BY anchor_id"))
            if "entities" in tables
            else []
        )
    mapping = compare_modes(
        MappingResolver(db),
        lambda r, x: r.resolve({str(x[0]): str(x[1])}),
        sample,
        rounds,
    )
    operations = {}
    if names:
        for key, lookup in (
            ("names", lambda r, x: r.names(x[0], x[1])),
            ("search", lambda r, x: r.search(x[3])),
            ("search_language", lambda r, x: r.search(x[3], language=x[2])),
        ):
            operations[key] = compare_modes(
                TitleNameResolver(db), lookup, names, rounds
            )
    if anchors:
        operations["anchor"] = compare_modes(
            AnchorResolver(db),
            lambda r, x: r.ids_for(x[0]),
            anchors,
            rounds,
        )
    with db.open("rb") as handle:
        db_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    return {
        "kind": "mapping-resolver-warm-sequential-v2",
        "environment": f"{platform.system()} / Python {sys.version_info.major}.{sys.version_info.minor} / SQLite {sqlite3.sqlite_version}",
        "cache_mode": "warm",
        "timing_scope": "lookup-call-only; session opening and warmup excluded",
        "database": db.name,
        "database_sha256": db_hash,
        "database_bytes": db.stat().st_size,
        **mapping,
        "operations": operations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark released SQLite lookups with and without read sessions"
    )
    parser.add_argument("--db", type=Path, default=Path("data/mappings/mappings.db"))
    parser.add_argument("--samples", type=int, default=1200)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261101)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    payload = benchmark(args.db, args.samples, args.rounds, args.seed)
    report = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
