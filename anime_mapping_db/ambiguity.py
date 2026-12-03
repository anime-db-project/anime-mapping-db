"""Explain ambiguous directions without changing identity equivalence.

The unit is (source node, target namespace), not a title or a bad record.
Only explicit source scope/episode claims for an existing candidate pair are
used. No title similarity, arbitrary transitive joins or weight-based guesses.
"""

from __future__ import annotations

import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from collections import defaultdict
from contextlib import closing, contextmanager
from itertools import combinations
from pathlib import Path

from anime_mapping_db.storage.read_session import ReadSessionMixin

AMBIGUITY_PROFILE = "explicit-scope-v1"
DATASETS = {
    "anibridge/anibridge-mappings": 1,
    "Anime-Lists/anime-lists": 2,
    "cplieger/animap": 3,
}
DATASET_NAMES = {v: k for k, v in DATASETS.items()}
CATEGORIES = (
    "series_scope",
    "season_split",
    "special_scope",
    "episode_scope",
    "movie_scope",
    "partial_scope",
    "unknown_scope",
)
SHOWS = {"tvdb", "tmdb_tv"}


def _has(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('table','view')",
            (name,),
        ).fetchone()
        is not None
    )


def _positive(value):
    s = str(value) if value is not None else ""
    return s if re.fullmatch(r"[1-9][0-9]*", s) else None


def _season(value):
    s = str(value) if value is not None else ""
    return "s" + s if re.fullmatch(r"0|[1-9][0-9]*", s) else None


def _descriptor(raw):
    if not isinstance(raw, str):
        return None
    parts = raw.split(":")
    if len(parts) < 2:
        return None
    p, v = parts[:2]
    providers = {
        "anidb": "anidb",
        "mal": "mal",
        "anilist": "anilist",
        "tvdb_show": "tvdb",
        "tmdb_show": "tmdb_tv",
        "tvdb_movie": "tvdb_movie",
        "tmdb_movie": "tmdb_movie",
        "imdb_movie": "imdb",
        "imdb_show": "imdb",
    }
    provider = providers.get(p)
    if provider is None or (
        not re.fullmatch(r"tt[0-9]+", v) if provider == "imdb" else not _positive(v)
    ):
        return None
    if p == "anidb":
        scope = {"R": "regular", "S": "special", "O": "other"}.get(
            parts[2] if len(parts) == 3 else ""
        )
    elif p in {"tvdb_show", "tmdb_show"}:
        scope = (
            parts[2]
            if len(parts) == 3 and re.fullmatch(r"s(?:0|[1-9][0-9]*)", parts[2])
            else None
        )
    elif len(parts) == 2:
        scope = (
            "movie"
            if p.endswith("_movie")
            else "series"
            if p.endswith("_show")
            else "title"
        )
    else:
        scope = None
    return (provider, v, scope) if scope else None


def _range(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[1-9][0-9]*(?:-[1-9][0-9]*)?", value
    ):
        return None
    lo, _, hi = value.partition("-")
    a, b = int(lo), int(hi or lo)
    return (a, b) if a <= b <= 1000000 else None


def _range_set(values):
    """Empty means incomplete/unknown, not zero episodes. Never expand ranges."""
    if not values:
        return ""
    parsed = [_range(v) for v in values]
    if any(v is None for v in parsed):
        return ""
    out = []
    for lo, hi in sorted(parsed):
        if out and lo <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(hi, out[-1][1]))
        else:
            out.append((lo, hi))
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def _bridge(path):
    import ijson

    with path.open("rb") as f:
        for raw, targets in ijson.kvitems(f, ""):
            a = _descriptor(raw)
            if a is None or not isinstance(targets, dict):
                continue
            for raw_b, mapping in targets.items():
                b = _descriptor(raw_b)
                if b is None or not isinstance(mapping, dict) or not mapping:
                    continue
                # Retain exact closed episode-range sets, not inferred episode
                # pairs. Open/compound/unsupported expressions are unknown.
                yield a, b, tuple(mapping), tuple(mapping.values())


def _xml(path):
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag.rsplit("}", 1)[-1] != "anime":
            continue
        aid = _positive(el.get("anidbid"))
        if aid:
            for provider, id_field, season_field in (
                ("tvdb", "tvdbid", "defaulttvdbseason"),
                ("tmdb_tv", "tmdbtv", "tmdbseason"),
            ):
                external, scope = (
                    _positive(el.get(id_field)),
                    _season(el.get(season_field)),
                )
                if external and scope:
                    yield ("anidb", aid, "title"), (provider, external, scope), (), ()
            tvdb = _positive(el.get("tvdbid"))
            if tvdb:
                for m in el.findall("./mapping-list/mapping"):
                    season, anidb = _season(m.get("tvdbseason")), m.get("anidbseason")
                    kind = {"0": "special", "1": "regular"}.get(anidb)
                    if season and kind:
                        # Mapping-list syntax also supports offsets and
                        # non-contiguous lists. Do not invent interval bounds.
                        yield ("anidb", aid, kind), ("tvdb", tvdb, season), (), ()
        el.clear()


def _animap(path):
    import ijson

    with path.open("rb") as f:
        for item in ijson.items(f, "anime.item"):
            if not isinstance(item, dict) or not (
                aid := _positive(item.get("anidb_id"))
            ):
                continue
            for run in item.get("episodes") or []:
                if not isinstance(run, dict):
                    continue
                kind = run.get("kind")
                if kind not in {
                    "regular",
                    "special",
                    "other",
                    "credit",
                    "trailer",
                    "parody",
                    "promotion",
                }:
                    continue
                lo, hi = _positive(run.get("start")), _positive(run.get("end"))
                ranges = (f"{lo}-{hi}",) if lo and hi else ()
                a = ("anidb", aid, kind)
                for target in run.get("tvdb") or []:
                    if not isinstance(target, dict):
                        continue
                    v = _positive(target.get("series", item.get("tvdb_id")))
                    scope = _season(target.get("season"))
                    if v and scope:
                        # Target episode_ids are not episode numbers; do not
                        # reconstruct ranges by assuming consecutive numbering.
                        yield a, ("tvdb", v, scope), ranges, ()
                for target in run.get("tmdb_movies") or []:
                    if v := _positive(target):
                        yield a, ("tmdb_movie", v, "movie"), ranges, ()


READERS = {1: _bridge, 2: _xml, 3: _animap}


def _disjoint(left, right):
    if not left or not right:
        return False
    a = [_range(x) for x in left.split(",")]
    b = [_range(x) for x in right.split(",")]
    return all(x[1] < y[0] or y[1] < x[0] for x in a for y in b)


def _classify(provider, targets, claims):
    """Classify documented scope differences, not proven mapping correctness.

    A specific category requires every candidate to have evidence in one
    dataset, with disjoint explicit source buckets or closed episode ranges.
    """
    by_dataset = defaultdict(lambda: defaultdict(list))
    for target, dataset, scope, ranges in claims:
        by_dataset[dataset][target].append((scope, ranges))
    covered = len({t for t, *_ in claims})
    findings = []
    for dataset, by_target in by_dataset.items():
        if set(by_target) != targets:
            continue
        buckets = {}
        for target, rows in by_target.items():
            grouped = defaultdict(list)
            for scope, ranges in rows:
                grouped[scope].append(ranges)
            buckets[target] = {
                scope: _range_set(tuple(v for r in ranges for v in r.split(",")))
                if all(ranges)
                else ""
                for scope, ranges in grouped.items()
            }
        all_scopes = set().union(*(set(x) for x in buckets.values()))
        if not all(
            _disjoint(left[scope], right[scope])
            for left, right in combinations(buckets.values(), 2)
            for scope in left.keys() & right.keys()
        ):
            continue
        # A show with distinct seasons (possibly including s0) is structural.
        # When candidates share a season, require disjoint closed intervals
        # within that season. Season zero is an upstream bucket, not proof
        # that every individual episode is a special.
        seasons = all(s.startswith("s") and s[1:].isdigit() for s in all_scopes)
        if provider in SHOWS and seasons:
            reason = (
                "series_scope"
                if len(all_scopes) > 1
                else "special_scope"
                if all_scopes == {"s0"}
                else "season_split"
            )
        elif (
            provider == "anidb"
            and all_scopes
            <= {
                "regular",
                "special",
                "other",
                "credit",
                "trailer",
                "parody",
                "promotion",
            }
            and len(all_scopes) > 1
        ):
            reason = "special_scope"
        elif len(all_scopes) == 1 and all(
            all(bucket.values()) for bucket in buckets.values()
        ):
            scope = next(iter(all_scopes))
            reason = (
                "special_scope"
                if scope
                in {"special", "s0", "credit", "trailer", "parody", "promotion"}
                else "movie_scope"
                if scope == "movie"
                else "episode_scope"
            )
        else:
            continue
        findings.append((reason, dataset))
    if findings:
        # Distinct sources may describe different valid aspects. Keep all
        # per-candidate evidence and choose a deterministic summary category.
        category, dataset = min(findings, key=lambda x: (CATEGORIES.index(x[0]), x[1]))
        return category, dataset, covered
    return ("partial_scope" if covered else "unknown_scope"), None, covered


def build_ambiguity_index(conn, staged, source_hashes, previous: Path | None = None):
    """Build only explanatory rows for current ambiguous routes.

    Retain prior claims only for unchanged source hashes and still-existing
    ambiguous pairs. The graph, overrides, and AMDB assignments are untouched.
    """
    with _atomic_index(conn):
        return _build_ambiguity_index(conn, staged, source_hashes, previous)


@contextmanager
def _atomic_index(conn):
    conn.execute("SAVEPOINT ambiguity_rebuild")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK TO ambiguity_rebuild")
        conn.execute("RELEASE ambiguity_rebuild")
        raise
    else:
        conn.execute("RELEASE ambiguity_rebuild")


def _build_ambiguity_index(conn, staged, source_hashes, previous):
    from anime_mapping_db.storage.scope_storage import drop_compact_scope

    drop_compact_scope(
        conn,
        "ambiguity_scope_claims",
        (
            "ambiguity_scope_claims_packed",
            "ambiguity_scope_dictionary",
            "ambiguity_range_dictionary",
        ),
    )
    ddl = """
        DROP VIEW IF EXISTS ambiguous_mapping_routes;
        DROP VIEW IF EXISTS typed_ambiguity_relations;
        DROP TABLE IF EXISTS ambiguity_classifications;
        DROP TABLE IF EXISTS ambiguity_scope_claims;
        DROP TABLE IF EXISTS ambiguity_source_snapshots;
        CREATE TABLE ambiguity_source_snapshots(
            dataset INTEGER PRIMARY KEY, sha256 TEXT NOT NULL
        );
        CREATE TABLE ambiguity_scope_claims(
            a_node INTEGER NOT NULL REFERENCES nodes(id),
            b_node INTEGER NOT NULL REFERENCES nodes(id),
            dataset INTEGER NOT NULL REFERENCES ambiguity_source_snapshots(dataset),
            a_scope TEXT NOT NULL, b_scope TEXT NOT NULL,
            a_ranges TEXT NOT NULL, b_ranges TEXT NOT NULL,
            CHECK(a_node<b_node),
            PRIMARY KEY(a_node,b_node,dataset,a_scope,b_scope)
        ) WITHOUT ROWID;
        CREATE INDEX ambiguity_claims_reverse ON ambiguity_scope_claims(b_node,a_node);
        CREATE TABLE ambiguity_classifications(
            source_node INTEGER NOT NULL, target_provider TEXT NOT NULL,
            category TEXT NOT NULL, proof_dataset INTEGER,
            covered_candidates INTEGER NOT NULL,
            PRIMARY KEY(source_node,target_provider),
            FOREIGN KEY(source_node,target_provider) REFERENCES conflicts(source_node,target_provider),
            FOREIGN KEY(proof_dataset) REFERENCES ambiguity_source_snapshots(dataset)
        ) WITHOUT ROWID;
        CREATE VIEW typed_ambiguity_relations AS
            SELECT a_node AS source_node,b_node AS target_node,dataset,
                a_scope AS source_scope,b_scope AS target_scope,
                a_ranges AS source_ranges,b_ranges AS target_ranges,
                CASE WHEN a_scope GLOB 's[0-9]*' AND b_scope GLOB 's[0-9]*' THEN 'season_mapping'
                     WHEN a_scope GLOB 's[0-9]*' THEN 'series_contains_candidate'
                     WHEN b_scope GLOB 's[0-9]*' THEN 'season_of_candidate'
                     WHEN a_scope='special' OR b_scope='special' THEN 'special_episode_mapping'
                     WHEN a_scope='movie' OR b_scope='movie' THEN 'movie_episode_mapping'
                     ELSE 'episode_mapping' END AS relation_type
            FROM ambiguity_scope_claims
            UNION ALL
            SELECT b_node,a_node,dataset,b_scope,a_scope,b_ranges,a_ranges,
                CASE WHEN b_scope GLOB 's[0-9]*' AND a_scope GLOB 's[0-9]*' THEN 'season_mapping'
                     WHEN b_scope GLOB 's[0-9]*' THEN 'series_contains_candidate'
                     WHEN a_scope GLOB 's[0-9]*' THEN 'season_of_candidate'
                     WHEN a_scope='special' OR b_scope='special' THEN 'special_episode_mapping'
                     WHEN a_scope='movie' OR b_scope='movie' THEN 'movie_episode_mapping'
                     ELSE 'episode_mapping' END
            FROM ambiguity_scope_claims;
        CREATE VIEW ambiguous_mapping_routes AS
            SELECT n.provider,n.external_id,c.source_node,c.target_provider,
                c.candidate_ids_json,json_array_length(c.candidate_ids_json) AS candidates,
                COALESCE(a.category,'unknown_scope') AS category,
                a.proof_dataset,COALESCE(a.covered_candidates,0) AS covered_candidates
            FROM conflicts c JOIN nodes n ON n.id=c.source_node
            LEFT JOIN ambiguity_classifications a USING(source_node,target_provider);
    """
    from anime_mapping_db.storage.identity_storage import graph_fk_ddl, graph_fk_parent

    ddl = graph_fk_ddl(ddl, graph_fk_parent(conn))
    for statement in ddl.split(";"):
        if statement.strip():
            conn.execute(statement)
    nodes = {
        (p, v): n
        for n, p, v in conn.execute("SELECT id,provider,external_id FROM nodes")
    }
    routes = {}
    relevant = set()
    for source, provider, target_provider, raw in conn.execute(
        "SELECT c.source_node,n.provider,c.target_provider,c.candidate_ids_json "
        "FROM conflicts c JOIN nodes n ON n.id=c.source_node"
    ):
        targets = {nodes[target_provider, v] for v in json.loads(raw)}
        routes[source, target_provider] = provider, targets
        relevant.update(tuple(sorted((source, t))) for t in targets)

    all_claims = {}

    def add(a, b, dataset, ar, br):
        an, bn = nodes.get(a[:2]), nodes.get(b[:2])
        if an is None or bn is None or an == bn:
            return
        if an > bn:
            an, bn, a, b, ar, br = bn, an, b, a, br, ar
        if (an, bn) not in relevant:
            return
        key = (an, bn, dataset, a[2], b[2])
        row = all_claims.setdefault(key, [set(), set(), True, True])
        for i, rs in enumerate((ar, br)):
            if not rs or any(_range(v) is None for v in rs):
                row[i + 2] = False
            else:
                row[i].update(rs)

    used = {}
    for name, dataset in DATASETS.items():
        sha = source_hashes.get(name)
        if not sha:
            continue
        if name in staged:
            path, actual = staged[name]
            if actual != sha:
                raise ValueError(f"Scope snapshot fingerprint differs for {name}")
            for a, b, ar, br in READERS[dataset](Path(path)):
                add(a, b, dataset, ar, br)
            used[dataset] = sha
        elif previous is not None and previous.is_file():
            with closing(
                sqlite3.connect(previous.resolve().as_uri() + "?mode=ro", uri=True)
            ) as old:
                if not _has(old, "ambiguity_scope_claims") or not _has(
                    old, "ambiguity_source_snapshots"
                ):
                    continue
                if old.execute(
                    "SELECT sha256 FROM ambiguity_source_snapshots WHERE dataset=?",
                    (dataset,),
                ).fetchone() != (sha,):
                    continue
                for p, v, ap, q, w, bp, ar, br in old.execute(
                    """
                    SELECT a.provider,a.external_id,c.a_scope,b.provider,b.external_id,c.b_scope,c.a_ranges,c.b_ranges
                    FROM ambiguity_scope_claims c JOIN nodes a ON a.id=c.a_node
                    JOIN nodes b ON b.id=c.b_node WHERE c.dataset=?
                """,
                    (dataset,),
                ):
                    add(
                        (p, v, ap),
                        (q, w, bp),
                        dataset,
                        tuple(ar.split(",")) if ar else (),
                        tuple(br.split(",")) if br else (),
                    )
                used[dataset] = sha
    conn.executemany(
        "INSERT INTO ambiguity_source_snapshots VALUES(?,?)", sorted(used.items())
    )
    rows = []
    per_node = defaultdict(list)
    for (a, b, d, ascope, bscope), (ar, br, af, bf) in sorted(all_claims.items()):
        ra, rb = _range_set(ar) if af else "", _range_set(br) if bf else ""
        rows.append((a, b, d, ascope, bscope, ra, rb))
        per_node[a].append((b, d, ascope, ra))
        per_node[b].append((a, d, bscope, rb))
    conn.executemany("INSERT INTO ambiguity_scope_claims VALUES(?,?,?,?,?,?,?)", rows)
    classifications = []
    for (source, tp), (provider, targets) in sorted(routes.items()):
        category, dataset, covered = _classify(
            provider,
            targets,
            [claim for claim in per_node.get(source, ()) if claim[0] in targets],
        )
        if covered:
            classifications.append((source, tp, category, dataset, covered))
    conn.executemany(
        "INSERT INTO ambiguity_classifications VALUES(?,?,?,?,?)", classifications
    )
    conn.execute("ANALYZE ambiguity_scope_claims")
    conn.execute("ANALYZE ambiguity_classifications")
    return ambiguity_summary(conn)


def ambiguity_summary(conn):
    if not _has(conn, "conflicts"):
        return None
    total, affected = conn.execute(
        "SELECT COUNT(*),COUNT(DISTINCT source_node) FROM conflicts"
    ).fetchone()
    result = {
        "routes": total,
        "affected_identifiers": affected,
        "classification_available": _has(conn, "ambiguous_mapping_routes"),
        "duplicate_node_ids": conn.execute(
            "SELECT COUNT(*) FROM (SELECT provider,external_id FROM nodes GROUP BY 1,2 HAVING COUNT(*)>1)"
        ).fetchone()[0],
        "confirmed_error_count": None,
    }
    if result["classification_available"]:
        counts = dict(
            conn.execute(
                "SELECT category,COUNT(*) FROM ambiguous_mapping_routes GROUP BY category"
            )
        )
        result["categories"] = {key: counts.get(key, 0) for key in CATEGORIES}
        result["not_evaluated"] = [
            "compilation_scope",
            "duplicate_entry",
            "outdated_mapping",
            "source_disagreement",
        ]
        result["claims"] = conn.execute(
            "SELECT COUNT(*) FROM ambiguity_scope_claims"
        ).fetchone()[0]
        result["sources"] = [
            DATASET_NAMES[d]
            for (d,) in conn.execute(
                "SELECT dataset FROM ambiguity_source_snapshots ORDER BY dataset"
            )
        ]
        result["top_directions"] = [
            {"source": p, "target": t, "routes": n}
            for p, t, n in conn.execute(
                "SELECT provider,target_provider,COUNT(*) FROM ambiguous_mapping_routes GROUP BY 1,2 ORDER BY 3 DESC,1,2 LIMIT 10"
            )
        ]
    return result


class AmbiguityResolver(ReadSessionMixin):
    """Read-only directional explanations; never return automatic mappings."""

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)

    def _connect(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def routes_for(self, provider, external_id):
        if not self.path.is_file():
            return []
        with self._read_connection() as conn:
            if not _has(conn, "ambiguous_mapping_routes"):
                return []
            result = []
            for sn, tp, raw, category, dataset, covered in conn.execute(
                """
                SELECT c.source_node,c.target_provider,c.candidate_ids_json,
                    COALESCE(a.category,'unknown_scope'),a.proof_dataset,COALESCE(a.covered_candidates,0)
                FROM nodes n JOIN conflicts c ON c.source_node=n.id
                LEFT JOIN ambiguity_classifications a USING(source_node,target_provider)
                WHERE n.provider=? AND n.external_id=? ORDER BY c.target_provider
            """,
                (provider, str(external_id)),
            ):
                candidates = json.loads(raw)
                proof = defaultdict(list)
                for tid, d, ss, ts, sr, tr, relation in conn.execute(
                    """
                    SELECT n.external_id,r.dataset,r.source_scope,r.target_scope,r.source_ranges,r.target_ranges,r.relation_type
                    FROM typed_ambiguity_relations r JOIN nodes n ON n.id=r.target_node
                    WHERE r.source_node=? AND n.provider=? ORDER BY n.external_id,r.dataset,r.source_scope,r.target_scope
                """,
                    (sn, tp),
                ):
                    if tid in candidates:
                        proof[tid].append(
                            {
                                "dataset": DATASET_NAMES[d],
                                "source_scope": ss,
                                "target_scope": ts,
                                "source_ranges": sr.split(",") if sr else [],
                                "target_ranges": tr.split(",") if tr else [],
                                "relation_type": relation,
                            }
                        )
                result.append(
                    {
                        "target_provider": tp,
                        "category": category,
                        "proof_dataset": DATASET_NAMES.get(dataset),
                        "covered_candidates": covered,
                        "candidate_ids": candidates,
                        "candidate_evidence": dict(proof),
                    }
                )
            return result
