"""Conservative title reference coverage and corroborated movie enrichment.

A scoped candidate is never identity equivalence. Only explicit same-item
movie claims, corroborated by another native record, may become new graph IDs.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from anime_mapping_db.database import MappingRecord
from anime_mapping_db.storage.read_session import ReadSessionMixin

SCOPED_LINK_PROFILE = "scoped-anchor-movie-v1"
WIKIDATA_DATASET = "Wikidata multi-ID"
MOVIE_GROUP = "wikidata-movie-corroborated"
WORLDART_GROUP = "shikimori-worldart-corroborated"
SHIKIMORI_DATASET = "SHIKIMORI title and alias catalogue"
PROPERTIES = {
    "P2603": ("kinopoisk", "series_or_title"),
    "P345": ("imdb", "series_or_title"),
    "P4947": ("tmdb_movie", "movie_reference"),
    "P4983": ("tmdb_tv", "series_reference"),
    "P4835": ("tvdb", "series_or_title"),
    "P12196": ("tvdb_movie", "movie_reference"),
    "P6127": ("letterboxd_slug", "slug_reference"),
}
TARGETS = (
    "kinopoisk",
    "worldart",
    "imdb",
    "tmdb",
    "tmdb_movie",
    "tmdb_tv",
    "tvdb",
    "tvdb_movie",
    "letterboxd_slug",
)
# A source record can be attached to a title group without assuming the target
# provider's scope. Translations, franchises and untyped season IDs are not
# identity targets.
DIRECT_SOURCES = ("animeon", "simkl", "wikidata", "shikimori", "kitsu", "anilist")
CORE = (
    "mal",
    "anilist",
    "anidb",
    "kitsu",
    "anisearch",
    "ann",
    "animeplanet",
    "livechart",
    "notify",
    "shikimori",
)


def _exists(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('table','view')",
            (name,),
        ).fetchone()
        is not None
    )


def read_wikidata_claims(path: Path):
    """Stream exact same-item claims from the existing ordered bulk snapshot."""
    import ijson
    from anime_mapping_db.importers.wikidata import _WIKIDATA_PROPERTY_FIELDS

    all_ids = defaultdict(lambda: defaultdict(set))
    with path.open("rb") as handle:
        for b in ijson.items(handle, "results.bindings.item"):
            if not isinstance(b, dict):
                continue
            qid = b.get("item", {}).get("value", "").rsplit("/", 1)[-1]
            if not re.fullmatch(r"Q[1-9][0-9]*", qid):
                continue
            ids = all_ids[qid]
            prop = b.get("prop", {}).get("value", "").rsplit("/", 1)[-1]
            raw = b.get("id", {}).get("value")
            if not isinstance(raw, str) or not raw or len(raw) > 500:
                continue
            if prop in PROPERTIES:
                provider, _ = PROPERTIES[prop]
                pattern = (
                    r"tt[0-9]+"
                    if provider == "imdb"
                    else r"[a-z0-9][a-z0-9-]*"
                    if provider == "letterboxd_slug"
                    else r"[1-9][0-9]*"
                )
                if re.fullmatch(pattern, raw):
                    ids[provider].add(raw)
            elif prop in _WIKIDATA_PROPERTY_FIELDS:
                provider, numeric = _WIKIDATA_PROPERTY_FIELDS[prop]
                if provider in CORE and (
                    not numeric or re.fullmatch(r"[1-9][0-9]*", raw)
                ):
                    ids[provider].add(raw)
    for qid, ids in sorted(all_ids.items()):
        yield qid, dict(ids)


def write_wikidata_references(conn, path: Path | None, previous: Path | None = None):
    """Retain exact Wikidata claims with source identity and scope, not URLs alone."""
    if path is None:
        if previous is not None and previous.is_file():
            with closing(
                sqlite3.connect(previous.resolve().as_uri() + "?mode=ro", uri=True)
            ) as prior:
                if _exists(prior, "title_catalogue_references"):
                    conn.executemany(
                        "INSERT OR IGNORE INTO title_catalogue_references VALUES(?,?,?,?,?,?)",
                        prior.execute(
                            "SELECT * FROM title_catalogue_references WHERE dataset=?",
                            (WIKIDATA_DATASET,),
                        ),
                    )
        return
    scopes = dict(PROPERTIES.values())

    def references():
        for qid, claims in read_wikidata_claims(path):
            for provider in sorted(scopes):
                for value in sorted(claims.get(provider, ())):
                    yield (
                        "wikidata",
                        qid,
                        provider,
                        value,
                        scopes[provider],
                        WIKIDATA_DATASET,
                    )
            if len(claims.get("tmdb_movie", ())) == 1 and not claims.get("tmdb_tv"):
                if claims.get("kinopoisk") or claims.get("imdb"):
                    for provider in CORE:
                        for value in sorted(claims.get(provider, ())):
                            yield (
                                "wikidata",
                                qid,
                                provider,
                                value,
                                "title_reference",
                                WIKIDATA_DATASET,
                            )

    conn.executemany(
        "INSERT OR IGNORE INTO title_catalogue_references VALUES(?,?,?,?,?,?)",
        references(),
    )


def retained_wikidata_claims(conn):
    if not _exists(conn, "title_catalogue_references"):
        return
    by_item = defaultdict(lambda: defaultdict(set))
    for qid, provider, value in conn.execute(
        "SELECT external_id,target_provider,target_id FROM title_catalogue_references "
        "WHERE provider='wikidata' AND dataset=?",
        (WIKIDATA_DATASET,),
    ):
        by_item[qid][provider].add(value)
    for qid, fields in sorted(by_item.items()):
        yield qid, dict(fields)


def _identity_groups(conn):
    """Compute exactly the existing anchor partition without allocating public IDs."""
    from anime_mapping_db.anchors import _union_find_components

    groups = {}
    identities = {
        node: (provider, external)
        for node, provider, external in conn.execute(
            "SELECT id,provider,external_id FROM nodes"
        )
    }
    for component in _union_find_components(conn):
        # The minimum node ID is used only inside this one build.
        group = min(component)
        for node in component:
            groups[identities[node]] = group
    return groups


def _references(conn):
    # Source-specific and catalogue projections may contain the same claim;
    # UNION ensures Kodik translations and duplicate projections cannot vote twice.
    selects = []
    if _exists(conn, "source_references"):
        selects.append(
            "SELECT source_provider,source_id,target_provider,target_id,relation_scope FROM source_references"
        )
    if _exists(conn, "title_catalogue_references"):
        selects.append(
            "SELECT provider,external_id,target_provider,target_id,relation_scope FROM title_catalogue_references"
        )
    if not selects:
        return []
    return conn.execute(" UNION ".join(selects)).fetchall()


def collect_candidates(conn, groups):
    """Return (provider,id,group) -> distinct (lineage, scope) claims.

    Only direct title records or a Kodik material's explicit Shikimori reference
    may anchor a claim. A shared IMDb/TMDB/KP value is never used as a bridge.
    """
    refs = _references(conn)
    materials = defaultdict(set)
    for source, sid, target, tid, scope in refs:
        if source == "kodik" and target == "shikimori" and scope == "title_reference":
            if (group := groups.get(("shikimori", tid))) is not None:
                materials[sid].add(group)
    result = defaultdict(set)
    for source, sid, target, tid, scope in refs:
        if target not in TARGETS:
            continue
        if source == "kodik":
            # Keep conflicting native references visible as distinct candidates.
            anchors = materials.get(sid, ())
        elif source in DIRECT_SOURCES:
            group = groups.get((source, sid))
            anchors = () if group is None else (group,)
        else:
            continue
        for anchor in anchors:
            result[target, tid, anchor].add((source, scope))
    return dict(result)


def _degrees(candidates):
    by_id, by_group = defaultdict(set), defaultdict(set)
    for provider, external, group in candidates:
        by_id[provider, external].add(group)
        by_group[provider, group].add(external)
    return by_id, by_group


def enrichment_records(
    conn, path: Path | None, *, shikimori_collected=False, wikidata_available=False
):
    """Plan new IDs only. Require typed movie match, explicit WD and native support.

    Existing nodes are never reassigned. Global many-to-one/one-to-many candidates
    and existing accepted or overridden competing routes are excluded.
    """
    if path is None and not wikidata_available and not shikimori_collected:
        return {}, None
    groups = _identity_groups(conn)
    claims = collect_candidates(conn, groups)
    by_id, by_group = _degrees(claims)
    existing = {(provider, group) for (provider, _), group in groups.items()}
    node_ids = {
        (p, v): n
        for n, p, v in conn.execute("SELECT id,provider,external_id FROM nodes")
    }
    blocked = set()
    for a, b, pa, pb in conn.execute("""
        SELECT e.a_node,e.b_node,a.provider,b.provider
        FROM edges e JOIN nodes a ON a.id=e.a_node JOIN nodes b ON b.id=e.b_node
        WHERE e.status='accepted' AND (a.provider IN ('kinopoisk','imdb','worldart') OR b.provider IN ('kinopoisk','imdb','worldart'))
    """):
        blocked.add((a, pb))
        blocked.add((b, pa))
    blocked.update(conn.execute("SELECT source_node,target_provider FROM conflicts"))
    override_routes = set()
    if _exists(conn, "mapping_overrides"):
        for p, v, t, tv in conn.execute(
            "SELECT source_provider,source_id,target_provider,target_id FROM mapping_overrides"
        ):
            override_routes.add((p, v, t))
            override_routes.add((t, tv, p))
    records = []
    planned = {}
    for qid, fields in (
        read_wikidata_claims(path)
        if path is not None
        else retained_wikidata_claims(conn)
        if wikidata_available
        else ()
    ):
        group = groups.get(("wikidata", qid))
        if group is None or fields.get("tmdb_tv") or ("tmdb_tv", group) in existing:
            continue
        movies = fields.get("tmdb_movie", ())
        if len(movies) != 1:
            continue
        movie = next(iter(movies))
        if groups.get(("tmdb_movie", movie)) != group:
            continue
        anchors = [("wikidata", qid), ("tmdb_movie", movie)]
        # Only same-item core IDs already in this group; never infer arbitrary
        # transitive identity and never create edges between existing nodes.
        cores = []
        contradictory = False
        for provider in CORE:
            vals = fields.get(provider, ())
            if len(vals) > 1:
                contradictory = True
                break
            for value in vals:
                known = groups.get((provider, value))
                if known is not None:
                    if known != group:
                        contradictory = True
                    else:
                        cores.append((provider, value))
        if contradictory or len(cores) < 2:
            continue
        anchors += cores
        for provider in ("kinopoisk", "imdb"):
            values = fields.get(provider, ())
            if len(values) != 1:
                continue
            external = next(iter(values))
            if (provider, external) in groups or (provider, group) in existing:
                continue
            key = provider, external, group
            lineages = {source for source, _ in claims.get(key, ())}
            if "wikidata" not in lineages or not lineages.intersection(
                {"kodik", "animeon"}
            ):
                continue
            if by_id[provider, external] != {group} or by_group[provider, group] != {
                external
            }:
                continue
            if any(
                (node_ids[p, v], provider) in blocked
                or (p, v, provider) in override_routes
                or (provider, external, p) in override_routes
                for p, v in anchors
            ):
                continue
            if (provider, external) in planned:
                continue
            planned[provider, external] = group
            for p, v in anchors:
                records.append(
                    MappingRecord(
                        record_key=f"movie:{qid}:{provider}:{external}:{p}",
                        ids={provider: (external,), p: (v,)},
                        evidence_group=MOVIE_GROUP,
                        weight=85,
                    )
                )
    result = {WIKIDATA_DATASET: records} if records else {}
    world_records = []
    if shikimori_collected:
        shiki_claims = defaultdict(set)
        for sid, external in conn.execute(
            "SELECT external_id,target_id FROM title_catalogue_references "
            "WHERE provider='shikimori' AND target_provider='worldart' "
            "AND relation_scope='title_reference' AND dataset=?",
            (SHIKIMORI_DATASET,),
        ):
            shiki_claims[external].add(sid)
        for (provider, external, group), votes in sorted(claims.items()):
            if provider != "worldart":
                continue
            if ("shikimori", "title_reference") not in votes or not any(
                lineage == "kodik" for lineage, _ in votes
            ):
                continue
            if (provider, external) in groups or (provider, group) in existing:
                continue
            if by_id[provider, external] != {group} or by_group[provider, group] != {
                external
            }:
                continue
            for sid in sorted(shiki_claims.get(external, ())):
                if groups.get(("shikimori", sid)) != group:
                    continue
                if (
                    (node_ids["shikimori", sid], provider) in blocked
                    or ("shikimori", sid, provider) in override_routes
                    or (provider, external, "shikimori") in override_routes
                ):
                    continue
                planned[provider, external] = group
                world_records.append(
                    MappingRecord(
                        record_key=f"worldart:{sid}:{external}",
                        ids={"shikimori": (sid,), provider: (external,)},
                        evidence_group=WORLDART_GROUP,
                        weight=85,
                    )
                )
    if world_records:
        result[SHIKIMORI_DATASET] = world_records
    return result, (groups, planned) if planned else None


def verify_movie_enrichment(conn, state):
    """Fail closed if a new graph node changes ANY previous partition."""
    if state is None:
        return
    before, planned = state
    after = _identity_groups(conn)
    old_to_new, new_to_old = {}, {}
    for identity, old in before.items():
        new = after.get(identity)
        if new is None:
            raise RuntimeError(f"Enrichment removed existing identity: {identity}")
        if (
            old_to_new.setdefault(old, new) != new
            or new_to_old.setdefault(new, old) != old
        ):
            raise RuntimeError("Movie enrichment changed an existing AMDB partition")
    for identity, old in planned.items():
        if after.get(identity) != old_to_new[old]:
            raise RuntimeError(
                f"Movie enrichment did not attach to its verified group: {identity}"
            )


def materialize_scoped_links(conn):
    """Small, indexed read-only association layer; no graph mutations."""
    from anime_mapping_db.storage.scope_storage import drop_compact_scope

    drop_compact_scope(
        conn,
        "scoped_anchor_link_claims",
        ("scoped_anchor_link_claims_packed", "scoped_claim_dictionary"),
    )
    ddl = """
        DROP VIEW IF EXISTS scoped_anchor_links;
        DROP TABLE IF EXISTS scoped_anchor_link_claims;
        CREATE TABLE scoped_anchor_link_claims(
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            anchor_id INTEGER NOT NULL,
            lineage TEXT NOT NULL, relation_scope TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,anchor_id,lineage,relation_scope)
        ) WITHOUT ROWID;
        CREATE INDEX scoped_anchor_link_claims_reverse
          ON scoped_anchor_link_claims(anchor_id,provider);
        CREATE VIEW scoped_anchor_links AS
          WITH pairs AS (
            SELECT provider,external_id,anchor_id,
                   COUNT(DISTINCT lineage) AS lineage_count
            FROM scoped_anchor_link_claims GROUP BY 1,2,3
          ), ids AS (
            SELECT provider,external_id,COUNT(*) AS anchor_count
            FROM pairs GROUP BY 1,2
          ), anchors AS (
            SELECT provider,anchor_id,COUNT(*) AS id_count
            FROM pairs GROUP BY 1,2
          )
          SELECT p.provider,p.external_id,p.anchor_id,p.lineage_count,
                 i.anchor_count,a.id_count,
                 CASE
                   WHEN i.anchor_count>1 OR a.id_count>1
                     OR EXISTS (
                        SELECT 1 FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                        JOIN entities e ON e.entity_id=en.entity_id
                        WHERE n.provider=p.provider AND n.external_id=p.external_id
                        AND e.anchor_id<>p.anchor_id
                     )
                     OR EXISTS (
                        SELECT 1 FROM entities e JOIN entity_nodes en ON en.entity_id=e.entity_id
                        JOIN nodes n ON n.id=en.node_id
                        WHERE e.anchor_id=p.anchor_id AND n.provider=p.provider
                        AND n.external_id<>p.external_id
                     ) THEN 'ambiguous'
                   WHEN p.lineage_count>=2 THEN 'corroborated'
                   ELSE 'single_source'
                 END AS status
          FROM pairs p JOIN ids i USING(provider,external_id)
          JOIN anchors a USING(provider,anchor_id);
    """
    for statement in ddl.split(";"):
        if statement.strip():
            conn.execute(statement)
    groups = {
        (provider, external): anchor
        for provider, external, anchor in conn.execute("""
            SELECT n.provider,n.external_id,e.anchor_id
            FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
            JOIN entities e ON e.entity_id=en.entity_id
        """)
    }
    candidates = collect_candidates(conn, groups)
    conn.executemany(
        "INSERT INTO scoped_anchor_link_claims VALUES(?,?,?,?,?)",
        (
            (provider, external, anchor, lineage, scope)
            for (provider, external, anchor), votes in sorted(candidates.items())
            for lineage, scope in sorted(votes)
        ),
    )


class ScopedLinkResolver(ReadSessionMixin):
    """Fast scoped lookups, including ambiguous results and original provenance."""

    def __init__(self, path: Path | str):
        super().__init__()
        self.path = Path(path)

    def _connect(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def _links(self, where, params):
        if not self.path.is_file():
            return []
        with self._read_connection() as conn:
            if not _exists(conn, "scoped_anchor_link_claims"):
                return []
            rows = conn.execute(
                "SELECT provider,external_id,anchor_id,lineage,relation_scope "
                f"FROM scoped_anchor_link_claims WHERE {where} ORDER BY 1,2,3,4,5",
                params,
            ).fetchall()
            by_pair = defaultdict(list)
            for p, v, a, lineage, scope in rows:
                by_pair[p, v, a].append({"lineage": lineage, "relation_scope": scope})
            results = []
            for (p, v, a), claims in by_pair.items():
                ac = conn.execute(
                    "SELECT COUNT(DISTINCT anchor_id) FROM scoped_anchor_link_claims "
                    "WHERE provider=? AND external_id=?",
                    (p, v),
                ).fetchone()[0]
                ic = conn.execute(
                    "SELECT COUNT(DISTINCT external_id) FROM scoped_anchor_link_claims "
                    "WHERE provider=? AND anchor_id=?",
                    (p, a),
                ).fetchone()[0]
                lc = len({c["lineage"] for c in claims})
                identity_member = (
                    conn.execute(
                        """
                    SELECT 1 FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                    JOIN entities e ON e.entity_id=en.entity_id
                    WHERE n.provider=? AND n.external_id=? AND e.anchor_id=?
                """,
                        (p, v, a),
                    ).fetchone()
                    is not None
                )
                graph_conflict = (
                    conn.execute(
                        """
                    SELECT 1 FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                    JOIN entities e ON e.entity_id=en.entity_id
                    WHERE n.provider=? AND n.external_id=? AND e.anchor_id<>?
                    UNION ALL
                    SELECT 1 FROM entities e JOIN entity_nodes en ON en.entity_id=e.entity_id
                    JOIN nodes n ON n.id=en.node_id
                    WHERE e.anchor_id=? AND n.provider=? AND n.external_id<>?
                    LIMIT 1
                """,
                        (p, v, a, a, p, v),
                    ).fetchone()
                    is not None
                )
                results.append(
                    {
                        "provider": p,
                        "external_id": v,
                        "anchor": f"amdb:{a}",
                        "status": "ambiguous"
                        if ac > 1 or ic > 1 or graph_conflict
                        else "corroborated"
                        if lc >= 2
                        else "single_source",
                        "anchor_count": ac,
                        "id_count": ic,
                        "identity_member": identity_member,
                        "claims": claims,
                    }
                )
            return results

    def anchors_for(self, provider: str, external_id: str):
        return self._links("provider=? AND external_id=?", (provider, str(external_id)))

    def references_for(self, anchor):
        from anime_mapping_db.anchors import parse_anchor

        return self._links("anchor_id=?", (parse_anchor(anchor),))

    def typed_tmdb_candidates(self, external_id: str):
        """Untyped TMDB is never an alias just because numeric IDs coincide."""
        value = str(external_id)
        untyped = self.anchors_for("tmdb", value)
        if not untyped or not self.path.is_file():
            return []
        with self._read_connection() as conn:
            typed = conn.execute(
                """
                SELECT n.provider,e.anchor_id FROM nodes n
                JOIN entity_nodes en ON en.node_id=n.id JOIN entities e ON e.entity_id=en.entity_id
                WHERE n.provider IN ('tmdb_movie','tmdb_tv') AND n.external_id=?
                ORDER BY n.provider,e.anchor_id
            """,
                (value,),
            ).fetchall()
        matches = [
            {"provider": p, "external_id": value, "anchor": f"amdb:{a}"}
            for p, a in typed
            if any(row["anchor"] == f"amdb:{a}" for row in untyped)
        ]
        for row in matches:
            row["status"] = (
                "typed_candidate"
                if (
                    len(typed) == 1
                    and len(untyped) == 1
                    and untyped[0]["status"] != "ambiguous"
                )
                else "ambiguous"
            )
        return matches
