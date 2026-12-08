"""Independent, source-attributed work structure and resources.

Relations are not equivalence edges. Native identifiers survive without an
AMDB assignment; names and identifiers reuse the existing catalogue inventory.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from anime_mapping_db.config.title_languages import canonical_language
from anime_mapping_db.identifier_types import NAMESPACE_TYPES
from anime_mapping_db.source_links import valid_resource_url
from anime_mapping_db.storage.read_session import ReadSessionMixin
from anime_mapping_db.title_names import NATIVE_SOURCES, clean_name, name_key

TABLES = (
    "work_relation_claims",
    "work_resource_claims",
    "work_formats",
    "work_entity_names",
)
VIEWS = ("franchises", "franchise_members", "work_relation_anchors")
RELATIONS = frozenset(
    {
        "has_member",
        "has_membership",
        "membership_release",
        "has_season",
        "has_episode",
        "has_special",
        "has_opening",
        "has_ending",
        "has_trailer",
        "has_music_video",
        "has_other",
        "has_message",
        "has_material",
        "uses_translation",
        "prequel",
        "sequel",
        "side_story",
        "parent",
        "alternative",
        "summary",
        "compilation",
        "spin_off",
        "other",
        "adaptation",
        "source",
        "character",
        "contains",
    }
)
RESOURCE_TYPES = frozenset(
    {
        "official_website",
        "franchise_website",
        "social",
        "wikipedia",
        "wiki",
        "source_card",
        "documentation",
        "legacy",
        "distribution",
    }
)
FORMATS = frozenset({"tv", "tv_short", "movie", "ova", "ona", "special", "music"})
_NAMESPACE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_POSITION = re.compile(r"(?:-?[0-9]{1,9}(?:\.[0-9]{1,18})?|S[0-9]{1,4}E[0-9]{1,9})")


def create_work_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS work_relation_claims (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            relation TEXT NOT NULL,
            target_provider TEXT NOT NULL, target_id TEXT NOT NULL,
            position TEXT NOT NULL, dataset TEXT NOT NULL, source_field TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,relation,target_provider,target_id,position,dataset,source_field)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS work_relation_reverse
            ON work_relation_claims(target_provider,target_id,relation);
        CREATE TABLE IF NOT EXISTS work_resource_claims (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            url TEXT NOT NULL, link_type TEXT NOT NULL, language TEXT NOT NULL,
            dataset TEXT NOT NULL, source_field TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,url,link_type,language,dataset,source_field)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS work_formats (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            format TEXT NOT NULL, dataset TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,format,dataset)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS work_entity_names (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            language TEXT NOT NULL, kind TEXT NOT NULL,
            name TEXT NOT NULL, normalized_name TEXT NOT NULL,
            dataset TEXT NOT NULL, source_field TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,language,kind,name,normalized_name,dataset,source_field)
        ) WITHOUT ROWID;
    """)
    # Matching-only input. Never write these descriptive attributes into
    # either published SQLite database, including the writable local runtime.
    conn.executescript("""
        CREATE TEMP TABLE IF NOT EXISTS work_match_facts (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            year TEXT NOT NULL, format TEXT NOT NULL, episodes TEXT NOT NULL,
            dataset TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,year,format,episodes,dataset)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS temp.work_match_facts_lookup
            ON work_match_facts(year,format,episodes,provider,external_id);
    """)


def _exists(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('table','view')",
            (name,),
        ).fetchone()
        is not None
    )


def _identity(provider, value):
    if (
        not isinstance(provider, str)
        or not _NAMESPACE.fullmatch(provider)
        or not isinstance(value, str)
        or not 1 <= len(value) <= 500
        or any(ord(c) <= 32 or ord(c) == 127 for c in value)
    ):
        raise ValueError("Invalid work identity")
    return provider, value


def _field(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 100
        or not re.fullmatch(r"[A-Za-z0-9_.:-]+", value)
    ):
        raise ValueError("Invalid work claim field")
    return value


def _position(value):
    if value in ("", None):
        return ""
    if isinstance(value, bool):
        raise ValueError("Invalid work position")
    value = str(value)
    if not _POSITION.fullmatch(value):
        raise ValueError("Invalid work position")
    return value


def _relation(value):
    if value not in RELATIONS and not (
        isinstance(value, str) and re.fullmatch(r"bangumi_relation_[0-9]{1,5}", value)
    ):
        raise ValueError("Invalid work relation")
    return value


def make_facts(year=None, format=None, episodes=None):
    """Only explicit source metadata; incomplete facts are retained."""
    result = {}
    if type(year) is int and 1800 <= year <= 2200:
        result["year"] = str(year)
    if isinstance(format, str) and format in FORMATS:
        result["format"] = format
    if type(episodes) is int and 1 <= episodes <= 100000:
        result["episodes"] = str(episodes)
    return result


def add_resource(row, url, kind, field, language="und"):
    """Add an explicitly labelled public resource, not a title-card guess."""
    if kind not in RESOURCE_TYPES or not valid_resource_url(url):
        return
    path = urlsplit(url).path
    if re.search(
        r"(?:^|/)(?:embed|player|stream|download|episodes?|api|redir|redirect)(?:/|$)",
        path,
        re.I,
    ):
        return
    claim = {"url": url, "type": kind, "field": _field(field), "language": language}
    claims = row.setdefault("work_links", [])
    if claim not in claims:
        claims.append(claim)


def related(
    row,
    provider,
    external_id,
    relation,
    field,
    *,
    position="",
    reverse=False,
    names=None,
    links=None,
    membership=None,
):
    claim = {
        "provider": provider,
        "id": str(external_id),
        "relation": relation,
        "field": field,
    }
    if position not in ("", None):
        claim["position"] = _position(position)
    if reverse:
        claim["reverse"] = True
    if names:
        claim["names"] = names
    if links:
        claim["links"] = links
    if membership is not None:
        mp, mid = _identity(*membership)
        claim["membership"] = {"provider": mp, "id": mid}
    _identity(provider, claim["id"])
    _relation(relation)
    _field(field)
    row.setdefault("work_relations", []).append(claim)


def _names(conn, provider, external, dataset, importer, claims):
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("Invalid work name claim")
        name = clean_name(claim.get("name"))
        if name is None or claim.get("kind") not in {"primary", "original", "alias"}:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO work_entity_names VALUES(?,?,?,?,?,?,?,?)",
            (
                provider,
                external,
                canonical_language(claim.get("language"), importer=importer),
                claim["kind"],
                name,
                name_key(name),
                dataset,
                _field(claim["field"]),
            ),
        )


def _resources(conn, provider, external, dataset, claims):
    for claim in claims:
        url = claim["url"]
        kind = claim["type"]
        # Revalidate snapshots independently of the collector.
        if kind not in RESOURCE_TYPES or not valid_resource_url(url):
            raise ValueError("Invalid work resource")
        if re.search(
            r"(?:^|/)(?:embed|player|stream|download|episodes?|api|redir|redirect)(?:/|$)",
            urlsplit(url).path,
            re.I,
        ):
            raise ValueError("Playback or API URL in work resource")
        conn.execute(
            "INSERT OR IGNORE INTO work_resource_claims VALUES(?,?,?,?,?,?,?)",
            (
                provider,
                external,
                url,
                kind,
                canonical_language(claim.get("language")),
                dataset,
                _field(claim["field"]),
            ),
        )


def write_work_catalogue(conn, importer, dataset, path, previous_db=None):
    """Store structural claims independently of graph membership."""
    if importer not in {
        "titles_anilist",
        "titles_shikimori",
        "titles_mal",
        "titles_kitsu",
        "titles_bangumi",
        "animeon",
        "titles_dublyazhnaya_telegram",
        "titles_aniliberty_franchises",
        "titles_anixart",
        "titles_anizone",
    }:
        return
    if path is None:
        if previous_db is None or not previous_db.is_file():
            return
        with closing(
            sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as old:
            for table, count in zip(TABLES, (8, 7, 4, 8), strict=True):
                if _exists(old, table):
                    conn.executemany(
                        f"INSERT OR IGNORE INTO {table} VALUES({','.join('?' * count)})",
                        old.execute(
                            f"SELECT * FROM {table} WHERE dataset=?", (dataset,)
                        ),
                    )
            if not _exists(old, "work_formats") and _exists(old, "work_match_facts"):
                conn.executemany(
                    "INSERT OR IGNORE INTO work_formats VALUES(?,?,?,?)",
                    (
                        row
                        for row in old.execute(
                            "SELECT DISTINCT provider,external_id,format,dataset FROM work_match_facts WHERE dataset=?",
                            (dataset,),
                        )
                        if row[2] in FORMATS
                    ),
                )
        return
    provider = NATIVE_SOURCES[importer]
    rows = json.loads(path.read_text("utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Invalid work catalogue snapshot")
    for row in rows:
        # Legacy native snapshots may have no work claims at all.
        if not any(
            k in row
            for k in ("work_relations", "work_links", "match_facts", "entity_names")
        ):
            continue
        subject = _identity(provider, str(row["id"]))
        _resources(conn, *subject, dataset, row.get("work_links", []))
        _names(conn, *subject, dataset, importer, row.get("entity_names", []))
        facts = row.get("match_facts")
        if facts:
            try:
                valid = make_facts(
                    int(facts["year"]) if "year" in facts else None,
                    facts.get("format"),
                    int(facts["episodes"]) if "episodes" in facts else None,
                )
            except (TypeError, ValueError):
                raise ValueError("Invalid matching facts") from None
            if facts != valid:
                raise ValueError("Invalid matching facts")
            if facts.get("format") in FORMATS:
                conn.execute(
                    "INSERT OR IGNORE INTO work_formats VALUES(?,?,?,?)",
                    (*subject, facts["format"], dataset),
                )
            conn.execute(
                "INSERT OR IGNORE INTO temp.work_match_facts VALUES(?,?,?,?,?,?)",
                (
                    *subject,
                    facts.get("year", ""),
                    facts.get("format", ""),
                    facts.get("episodes", ""),
                    dataset,
                ),
            )
        for claim in row.get("work_relations", []):
            target = _identity(claim["provider"], claim["id"])
            if target == subject:
                continue
            reverse = claim.get("reverse", False)
            if type(reverse) is not bool:
                raise ValueError("Invalid work relation direction")
            left, right = (target, subject) if reverse else (subject, target)
            conn.execute(
                "INSERT OR IGNORE INTO work_relation_claims VALUES(?,?,?,?,?,?,?,?)",
                (
                    *left,
                    _relation(claim["relation"]),
                    *right,
                    _position(claim.get("position")),
                    dataset,
                    _field(claim["field"]),
                ),
            )
            if membership := claim.get("membership"):
                if claim["relation"] != "has_member":
                    raise ValueError(
                        "Membership identity requires a franchise relation"
                    )
                middle = _identity(membership["provider"], membership["id"])
                if middle in (left, right):
                    raise ValueError("Invalid franchise membership identity")
                conn.executemany(
                    "INSERT OR IGNORE INTO work_relation_claims VALUES(?,?,?,?,?,?,?,?)",
                    (
                        (
                            *left,
                            "has_membership",
                            *middle,
                            _position(claim.get("position")),
                            dataset,
                            _field(claim["field"]),
                        ),
                        (
                            *middle,
                            "membership_release",
                            *right,
                            "",
                            dataset,
                            _field(claim["field"]),
                        ),
                    ),
                )
            _names(conn, *target, dataset, importer, claim.get("names", []))
            _resources(conn, *target, dataset, claim.get("links", []))


def import_existing_structure(conn):
    """Use only previously explicit scoped relationships, not title equivalence."""
    create_work_tables(conn)
    if _exists(conn, "source_references"):
        conn.executescript("""
            INSERT OR IGNORE INTO work_relation_claims
                SELECT target_provider,target_id,'has_member',source_provider,source_id,'',
                    source_provider,'source_references.franchise'
                FROM source_references
                WHERE source_provider='animeon' AND target_provider='animeon_franchise'
                  AND relation_scope='franchise' AND NOT EXISTS (SELECT 1 FROM work_relation_claims w WHERE w.provider=source_references.target_provider AND w.external_id=source_references.target_id AND w.target_provider=source_references.source_provider AND w.target_id=source_references.source_id AND w.relation='has_member');
            INSERT OR IGNORE INTO work_relation_claims
                SELECT source_provider,source_id,'uses_translation',target_provider,target_id,'',
                    source_provider,'source_references.translation'
                FROM source_references WHERE source_provider='kodik'
                  AND target_provider='kodik_translation' AND relation_scope='translation';
            INSERT OR IGNORE INTO work_relation_claims
                SELECT target_provider,target_id,'has_material',source_provider,source_id,'',
                    source_provider,'source_references.title_reference'
                FROM source_references WHERE source_provider='kodik'
                  AND target_provider='shikimori' AND relation_scope='title_reference';
            INSERT OR IGNORE INTO work_relation_claims
                SELECT source_provider,source_id,'has_material',target_provider,target_id,'',
                    source_provider,'source_references.material'
                FROM source_references WHERE source_provider='animeon'
                  AND target_provider='kodik' AND relation_scope='material';
        """)
    if _exists(conn, "title_catalogue_references"):
        conn.executescript("""
            INSERT OR IGNORE INTO work_relation_claims
                SELECT provider,external_id,'has_season',target_provider,target_id,'',
                    dataset,'title_catalogue_references.season'
                FROM title_catalogue_references
                WHERE provider='bsto_series' AND target_provider='bsto_season'
                  AND relation_scope='season_reference';
            INSERT OR IGNORE INTO work_relation_claims
                SELECT target_provider,target_id,'has_season',provider,external_id,'',
                    dataset,'title_catalogue_references.series'
                FROM title_catalogue_references
                WHERE provider='franime_season' AND target_provider='franime_series'
                  AND relation_scope='series_reference';
            INSERT OR IGNORE INTO work_relation_claims
                SELECT provider,external_id,'has_message',target_provider,target_id,'',
                    dataset,'title_catalogue_references.message'
                FROM title_catalogue_references
                WHERE provider='dublyazhnaya_telegram_title'
                  AND target_provider='dublyazhnaya_telegram_message'
                  AND relation_scope='episode_reference'
                  AND NOT EXISTS (
                    SELECT 1 FROM work_relation_claims w
                    WHERE w.provider=title_catalogue_references.provider
                      AND w.external_id=title_catalogue_references.external_id
                      AND w.target_provider=title_catalogue_references.target_provider
                      AND w.target_id=title_catalogue_references.target_id
                      AND w.relation='has_message'
                  );
        """)
    # Keep every child/parent ID in the existing inventory, not the graph.
    conn.executescript("""
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT provider,external_id,dataset FROM work_relation_claims;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT target_provider,target_id,dataset FROM work_relation_claims;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT provider,external_id,dataset FROM work_resource_claims;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT provider,external_id,dataset FROM work_entity_names;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT provider,external_id,dataset FROM work_formats;
    """)


def create_work_views(conn):
    """Views are created after stable AMDB anchors have been materialized."""
    if not _exists(conn, "work_relation_claims") or not _exists(conn, "entities"):
        return
    conn.executescript("""
        CREATE VIEW IF NOT EXISTS franchises AS
            SELECT DISTINCT 'franchise:'||provider||':'||external_id AS franchise_key,
                provider,external_id FROM work_relation_claims WHERE relation='has_member'
            UNION SELECT DISTINCT 'franchise:'||provider||':'||external_id,provider,external_id
            FROM work_entity_names WHERE provider IN ('animeon_franchise','aniliberty_franchise');
        CREATE VIEW IF NOT EXISTS franchise_members AS
            SELECT DISTINCT 'franchise:'||w.provider||':'||w.external_id AS franchise_key,
                w.provider AS franchise_provider,w.external_id AS franchise_id,
                w.target_provider AS provider,w.target_id AS external_id,
                (SELECT e.anchor_id FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                 JOIN entities e ON e.entity_id=en.entity_id
                 WHERE n.provider=w.target_provider AND n.external_id=w.target_id) AS anchor_id,
                w.dataset
            FROM work_relation_claims w
            WHERE w.relation='has_member';
        CREATE VIEW IF NOT EXISTS work_relation_anchors AS
            SELECT w.*,
                (SELECT e.anchor_id FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                 JOIN entities e ON e.entity_id=en.entity_id
                 WHERE n.provider=w.provider AND n.external_id=w.external_id) AS anchor_id,
                (SELECT e.anchor_id FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                 JOIN entities e ON e.entity_id=en.entity_id
                 WHERE n.provider=w.target_provider AND n.external_id=w.target_id) AS target_anchor_id
            FROM work_relation_claims w;
    """)
    if _exists(conn, "title_catalogue_ids"):
        conn.execute("""
            CREATE VIEW IF NOT EXISTS unmatched_catalogue AS
            SELECT DISTINCT i.provider,i.external_id
            FROM title_catalogue_ids i
            WHERE NOT EXISTS(
                SELECT 1 FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                JOIN entity_nodes peer ON peer.entity_id=en.entity_id AND peer.node_id<>en.node_id
                WHERE n.provider=i.provider AND n.external_id=i.external_id
            )
        """)


class WorkResolver(ReadSessionMixin):
    """Read native structure, franchise membership and independent data."""

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)

    def _connect(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def _query(self, sql, args=()):
        if not self.path.is_file():
            return []
        with self._read_connection() as conn:
            conn.row_factory = sqlite3.Row
            try:
                return [dict(row) for row in conn.execute(sql, args)]
            except sqlite3.OperationalError as exc:
                if str(exc).startswith("no such table: "):
                    return []
                raise

    def relations(self, provider, external_id, *, relation=None, incoming=False):
        col = "target_provider" if incoming else "provider"
        key = "target_id" if incoming else "external_id"
        sql = f"SELECT * FROM work_relation_anchors WHERE {col}=? AND {key}=?"
        args = [provider, str(external_id)]
        if relation is not None:
            sql += " AND relation=?"
            args.append(_relation(relation))
        return self._query(
            sql
            + """ ORDER BY relation,(position=''),
                CASE WHEN position LIKE 'S%E%' THEN CAST(substr(position,2,instr(position,'E')-2) AS INTEGER) ELSE 0 END,
                CASE WHEN position LIKE 'S%E%' THEN CAST(substr(position,instr(position,'E')+1) AS REAL) ELSE CAST(position AS REAL) END,
                target_provider,target_id,dataset,source_field""",
            args,
        )

    def relations_for_amdb(self, anchor, *, relation=None, incoming=False):
        """Return source-scoped claims for every accepted ID of an AMDB title."""
        from anime_mapping_db.anchors import AnchorResolver

        ids = AnchorResolver(self.path).ids_for(anchor)
        with self.session():
            return [
                claim
                for provider, external_ids in ids.items()
                for external_id in external_ids
                for claim in self.relations(
                    provider, external_id, relation=relation, incoming=incoming
                )
            ]

    def franchises_for(self, provider, external_id):
        # A known AMDB title can see source-native franchise memberships
        # through all its accepted identifiers; unmatched IDs still work.
        return self._query(
            """SELECT DISTINCT f.franchise_key,f.franchise_provider,f.franchise_id
            FROM franchise_members f
            WHERE (f.provider=? AND f.external_id=?)
               OR f.anchor_id IN (
                 SELECT e.anchor_id FROM nodes n JOIN entity_nodes en ON en.node_id=n.id
                 JOIN entities e USING(entity_id)
                 WHERE n.provider=? AND n.external_id=?
               )
            ORDER BY f.franchise_key""",
            (provider, str(external_id), provider, str(external_id)),
        )

    def franchise_group(self, franchise_key):
        """Resolve a source-native franchise key or any of its stable seeds."""
        rows = self._query(
            "SELECT group_id FROM franchise_group_assignments "
            "WHERE franchise_key=? OR native_group_id=?",
            (franchise_key, franchise_key),
        )
        return rows[0]["group_id"] if rows else None

    def group_franchises(self, group_id):
        group_id = self.franchise_group(group_id) or group_id
        return self._query(
            "SELECT * FROM franchise_group_assignments WHERE group_id=? ORDER BY franchise_key",
            (group_id,),
        )

    def group_members(self, group_id):
        group_id = self.franchise_group(group_id) or group_id
        return self._query(
            "SELECT * FROM franchise_group_members WHERE group_id=? "
            "ORDER BY anchor_id,provider,external_id,franchise_key,dataset",
            (group_id,),
        )

    def franchise_candidates(self, franchise_key, *, limit=100):
        """Overlapping confirmed AMDB members suggest, but never merge, franchises."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Limit must be 1..100")
        return self._query(
            """SELECT b.franchise_key,COUNT(DISTINCT b.anchor_id) AS shared_titles
            FROM franchise_members a JOIN franchise_members b USING(anchor_id)
            WHERE a.franchise_key=? AND b.franchise_key<>a.franchise_key
            GROUP BY b.franchise_key HAVING COUNT(DISTINCT b.anchor_id)>=2
            ORDER BY shared_titles DESC,b.franchise_key LIMIT ?""",
            (franchise_key, limit),
        )

    def franchise_members(self, franchise_key):
        return self._query(
            "SELECT * FROM franchise_members WHERE franchise_key=? ORDER BY provider,external_id,dataset",
            (franchise_key,),
        )

    def names(self, provider, external_id, *, language=None):
        sql = "SELECT * FROM work_entity_names WHERE provider=? AND external_id=?"
        args = [provider, str(external_id)]
        if language is not None:
            sql += " AND language=?"
            args.append(canonical_language(language))
        return self._query(sql + " ORDER BY language,kind,name,dataset", args)

    def resources(self, provider, external_id, *, link_type=None, language=None):
        sql = "SELECT * FROM work_resource_claims WHERE provider=? AND external_id=?"
        args = [provider, str(external_id)]
        if link_type is not None:
            sql += " AND link_type=?"
            args.append(link_type)
        if language is not None:
            sql += " AND language=?"
            args.append(canonical_language(language))
        return self._query(sql + " ORDER BY link_type,url,dataset,source_field", args)

    def unmatched(self, provider, *, limit=100, after=""):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Limit must be 1..1000")
        return self._query(
            "SELECT * FROM unmatched_catalogue WHERE provider=? AND external_id>? "
            "ORDER BY external_id LIMIT ?",
            (provider, after, limit),
        )

    def formats(self, provider, external_id):
        """Source-attributed format claims; contradictions remain visible."""
        return self._query(
            "SELECT * FROM work_formats WHERE provider=? AND external_id=? ORDER BY format,dataset",
            (provider, str(external_id)),
        )

    def sequence_candidates(self, provider, external_id, *, limit=20):
        """Read-only candidates corroborated by mapped prequels or sequels."""
        from anime_mapping_db.work_sequence import sequence_candidates

        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Limit must be 1..100")
        if not self.path.is_file():
            return []
        return sequence_candidates(self, provider, external_id, limit=limit)

    def candidates(self, provider, external_id, *, limit=20):
        """Exact multi-name candidates, never graph edges.

        Runtime retains format claims, not year or episode totals.
        Known contradictory formats veto a candidate; missing formats do
        not establish a match. These are not build-time equivalence decisions.
        """
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Limit must be 1..100")
        if NAMESPACE_TYPES.get(provider, (None, None, None))[1] != "title":
            return []
        if not self.path.is_file():
            return []
        with self._read_connection() as conn:
            has_formats = _exists(conn, "work_formats")
        format_filter = (
            """
            WHERE NOT EXISTS (
                SELECT 1 FROM work_formats a JOIN work_formats b
                ON b.provider=m.provider AND b.external_id=m.external_id
                WHERE a.provider=? AND a.external_id=? AND a.format<>b.format
            )
        """
            if has_formats
            else ""
        )
        return self._query(
            """
            WITH own_names AS (
                SELECT DISTINCT normalized_name FROM title_names
                WHERE provider=? AND external_id=? AND length(normalized_name)>=4
            ), matches AS (
                SELECT t.provider,t.external_id,COUNT(DISTINCT t.normalized_name) AS shared_names
                FROM own_names o JOIN title_names t USING(normalized_name)
                WHERE t.provider<>? GROUP BY t.provider,t.external_id
                HAVING COUNT(DISTINCT t.normalized_name)>=2
            )
            SELECT DISTINCT m.provider,m.external_id,e.anchor_id,m.shared_names,
                'exact_shared_names' AS reason
            FROM matches m
            JOIN identifier_namespaces ns ON ns.namespace=m.provider AND ns.identifier_type='title'
            LEFT JOIN nodes n ON n.provider=m.provider AND n.external_id=m.external_id
            LEFT JOIN entity_nodes en ON en.node_id=n.id
            LEFT JOIN entities e ON e.entity_id=en.entity_id
            """
            + format_filter
            + """
            ORDER BY m.shared_names DESC,m.provider,m.external_id LIMIT ?
        """,
            (
                provider,
                str(external_id),
                provider,
                *((provider, str(external_id)) if has_formats else ()),
                limit,
            ),
        )
