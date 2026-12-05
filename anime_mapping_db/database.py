from __future__ import annotations

import json
import logging
import time
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from contextlib import closing
from anime_mapping_db.config import MappingSourceSpec, mappings_db_path
from anime_mapping_db.storage.provenance import ONLY_DDL, has
from anime_mapping_db.storage.paired_evidence import (
    is_paired,
    edge_sql,
    validate_attached_pair,
)

SCHEMA_VERSION = 3
_EDGE_SCORE = """MIN(100,MAX(r.weight)+8*(COUNT(DISTINCT r.evidence_group_id)-1)
    +2*MIN(5,COUNT(*)-COUNT(DISTINCT r.evidence_group_id)))"""
_EDGE_STATUS = """CASE WHEN MAX(r.weight)>=80 OR COUNT(DISTINCT r.evidence_group_id)>=2
    THEN 'accepted' ELSE 'candidate' END"""


@dataclass(frozen=True, slots=True)
class MappingRecord:
    record_key: str
    ids: dict[str, tuple[str, ...]]
    evidence_group: str
    weight: int


@dataclass(frozen=True, slots=True)
class MappingBuildStats:
    datasets: int
    records: int
    evidence: int
    edges: int
    accepted_edges: int
    conflicts: int


def _clean_provider(value: object) -> str:
    return str(value or "").strip().casefold()


def _clean_id(value: object) -> str:
    return str(value or "").strip()


class MappingDatabaseBuilder:
    """Build compact runtime and provenance databases from streamed mappings.

    ``path`` is the small runtime database consumed by :class:`MappingResolver`.
    Provenance is written to ``evidence_path`` instead of being duplicated inside
    the runtime database. Both databases normalize ``(provider, external_id)`` to
    integer node IDs, so repeated provider/ID strings are stored only once.

    Importers still stream one source record at a time. The only in-memory global
    structure is a compact node/group ID cache; source datasets are never loaded
    wholesale into Python memory.
    """

    def __init__(self, path: Path, *, evidence_path: Path | None = None) -> None:
        self.path = Path(path)
        self.evidence_path = (
            Path(evidence_path)
            if evidence_path is not None
            else self.path.with_name(f"{self.path.stem}-evidence{self.path.suffix}")
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.evidence_path.parent.mkdir(parents=True, exist_ok=True)
        self.path.unlink(missing_ok=True)
        self.evidence_path.unlink(missing_ok=True)

        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA journal_mode=OFF")
        self.conn.execute("PRAGMA synchronous=OFF")
        self.conn.execute("PRAGMA temp_store=FILE")
        self.conn.execute("PRAGMA foreign_keys=ON")

        self.evidence_conn = sqlite3.connect(
            self.evidence_path.resolve().as_uri(), uri=True
        )
        self.evidence_conn.execute("PRAGMA journal_mode=OFF")
        self.evidence_conn.execute("PRAGMA synchronous=OFF")
        self.evidence_conn.execute("PRAGMA temp_store=FILE")
        self.evidence_conn.execute("PRAGMA foreign_keys=ON")

        self._node_cache: dict[tuple[str, str], int] = {}
        self._group_cache: dict[str, int] = {}
        self._evidence_node_cache_key: tuple | None = None
        self._provisional_revision: tuple[int, int] | None = None
        self._create_runtime_schema()
        self._create_evidence_schema()
        self.evidence_conn.execute(ONLY_DDL)
        self.evidence_conn.commit()

    def _create_runtime_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE nodes (
                id INTEGER PRIMARY KEY,
                provider TEXT NOT NULL,
                external_id TEXT NOT NULL,
                UNIQUE(provider, external_id)
            );

            CREATE TABLE edges (
                a_node INTEGER NOT NULL REFERENCES nodes(id),
                b_node INTEGER NOT NULL REFERENCES nodes(id),
                confidence INTEGER NOT NULL,
                status TEXT NOT NULL,
                evidence_count INTEGER NOT NULL,
                evidence_group_count INTEGER NOT NULL,
                max_weight INTEGER NOT NULL,
                PRIMARY KEY (a_node, b_node)
            ) WITHOUT ROWID;

            CREATE INDEX edges_a_lookup_idx
                ON edges(a_node, status, b_node);
            CREATE INDEX edges_b_lookup_idx
                ON edges(b_node, status, a_node);

            CREATE TABLE conflicts (
                source_node INTEGER NOT NULL REFERENCES nodes(id),
                target_provider TEXT NOT NULL,
                candidate_ids_json TEXT NOT NULL,
                reason TEXT NOT NULL,
                PRIMARY KEY (source_node, target_provider)
            ) WITHOUT ROWID;

            CREATE TABLE mapping_overrides (
                source_provider TEXT NOT NULL,
                source_id TEXT NOT NULL,
                target_provider TEXT NOT NULL,
                target_id TEXT NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('accept', 'reject')),
                reason TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (
                    source_provider, source_id, target_provider, target_id
                )
            ) WITHOUT ROWID;

            CREATE TABLE mapping_override_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_provider TEXT NOT NULL,
                source_id TEXT NOT NULL,
                target_provider TEXT NOT NULL,
                target_id TEXT NOT NULL,
                event TEXT NOT NULL CHECK(event IN ('set', 'delete')),
                override_action TEXT NOT NULL CHECK(override_action IN ('accept', 'reject')),
                reason TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                changed_at TEXT NOT NULL
            );

            CREATE INDEX mapping_override_history_route_idx
                ON mapping_override_history(
                    source_provider, source_id, target_provider, target_id, changed_at
                );
            """
        )
        self.conn.executemany(
            "INSERT INTO metadata(key, value) VALUES(?, ?)",
            (("schema_version", str(SCHEMA_VERSION)), ("database_role", "runtime")),
        )
        self.conn.commit()

    def _create_evidence_schema(self) -> None:
        self.evidence_conn.executescript(
            """
            CREATE TABLE metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE datasets (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                source_url TEXT NOT NULL,
                importer TEXT NOT NULL,
                license_note TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                downloaded_at TEXT NOT NULL,
                record_count INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE nodes (
                id INTEGER PRIMARY KEY,
                provider TEXT NOT NULL,
                external_id TEXT NOT NULL,
                UNIQUE(provider, external_id)
            );

            CREATE TABLE evidence_groups (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE
            );

            CREATE TABLE records (
                id INTEGER PRIMARY KEY,
                dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                record_key TEXT NOT NULL,
                evidence_group_id INTEGER NOT NULL REFERENCES evidence_groups(id),
                weight INTEGER NOT NULL,
                UNIQUE(dataset_id, record_key, evidence_group_id)
            );

            CREATE INDEX records_dataset_idx ON records(dataset_id, id);

            CREATE TABLE edge_evidence (
                record_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                a_node INTEGER NOT NULL REFERENCES nodes(id),
                b_node INTEGER NOT NULL REFERENCES nodes(id),
                PRIMARY KEY (record_id, a_node, b_node)
            ) WITHOUT ROWID;
            """
        )
        self.evidence_conn.executemany(
            "INSERT INTO metadata(key, value) VALUES(?, ?)",
            (("schema_version", str(SCHEMA_VERSION)), ("database_role", "evidence")),
        )
        self.evidence_conn.commit()

    def _node_id(self, provider: str, external_id: str) -> int:
        key = (provider, external_id)
        cached = self._node_cache.get(key)
        if cached is not None:
            return cached
        self.evidence_conn.execute(
            "INSERT OR IGNORE INTO nodes(provider, external_id) VALUES (?, ?)",
            key,
        )
        row = self.evidence_conn.execute(
            "SELECT id FROM nodes WHERE provider=? AND external_id=?",
            key,
        ).fetchone()
        if row is None:
            raise RuntimeError(
                f"Could not allocate mapping node {provider}:{external_id}"
            )
        node_id = int(row[0])
        self._node_cache[key] = node_id
        return node_id

    def _group_id(self, name: str) -> int:
        cleaned = str(name or "").strip() or "unknown"
        cached = self._group_cache.get(cleaned)
        if cached is not None:
            return cached
        self.evidence_conn.execute(
            "INSERT OR IGNORE INTO evidence_groups(name) VALUES (?)",
            (cleaned,),
        )
        row = self.evidence_conn.execute(
            "SELECT id FROM evidence_groups WHERE name=?",
            (cleaned,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Could not allocate evidence group {cleaned}")
        group_id = int(row[0])
        self._group_cache[cleaned] = group_id
        return group_id

    def ingest_dataset(
        self,
        spec: MappingSourceSpec,
        records: Iterable[MappingRecord],
        *,
        sha256: str,
        downloaded_at: str,
    ) -> int:
        cursor = self.evidence_conn.execute(
            """
            INSERT INTO datasets(
                name, source_url, importer, license_note, sha256, downloaded_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                spec.name,
                spec.url,
                spec.importer,
                spec.license_note,
                sha256,
                downloaded_at,
            ),
        )
        if cursor.lastrowid is None:
            raise RuntimeError("SQLite did not return a dataset row ID")
        dataset_id = int(cursor.lastrowid)
        record_count = 0

        for record in records:
            if self._insert_record(dataset_id, record):
                record_count += 1
            if record_count and record_count % 5000 == 0:
                self.evidence_conn.commit()

        self.evidence_conn.execute(
            "UPDATE datasets SET record_count=? WHERE id=?",
            (record_count, dataset_id),
        )
        self.evidence_conn.commit()
        return record_count

    def append_dataset_records(
        self, name: str, records: Iterable[MappingRecord]
    ) -> int:
        """Append revalidated derived claims to their original snapshot dataset."""
        row = self.evidence_conn.execute(
            "SELECT id FROM datasets WHERE name=?", (name,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown evidence dataset: {name}")
        dataset_id = int(row[0])
        count = sum(self._insert_record(dataset_id, record) for record in records)
        self.evidence_conn.execute(
            "UPDATE datasets SET record_count=(SELECT COUNT(*) FROM records WHERE dataset_id=?) WHERE id=?",
            (dataset_id, dataset_id),
        )
        self.evidence_conn.commit()
        return count

    def _insert_record(self, dataset_id: int, record: MappingRecord) -> bool:
        clean_nodes: list[tuple[str, str, int]] = []
        seen: set[tuple[str, str]] = set()
        for raw_provider, raw_values in record.ids.items():
            provider = _clean_provider(raw_provider)
            if not provider:
                continue
            for raw_id in raw_values:
                external_id = _clean_id(raw_id)
                key = (provider, external_id)
                if external_id and key not in seen:
                    seen.add(key)
                    clean_nodes.append((provider, external_id, self._node_id(*key)))

        if len({provider for provider, _external_id, _node_id in clean_nodes}) < 2:
            if clean_nodes:
                group_id = self._group_id(record.evidence_group)
                weight = max(0, min(int(record.weight), 100))
                for _, _, node_id in clean_nodes:
                    self.evidence_conn.execute(
                        "INSERT OR IGNORE INTO identifier_only_observations VALUES(?,?,?,?,?)",
                        (dataset_id, str(record.record_key), group_id, node_id, weight),
                    )
                    stored = self.evidence_conn.execute(
                        "SELECT weight FROM identifier_only_observations WHERE dataset_id=? AND record_key=? AND evidence_group_id=? AND node_id=?",
                        (dataset_id, str(record.record_key), group_id, node_id),
                    ).fetchone()[0]
                    if stored != weight:
                        raise ValueError(
                            "Conflicting identifier-only observation weight"
                        )
            return False

        group_id = self._group_id(record.evidence_group)
        weight = max(0, min(int(record.weight), 100))
        inserted_record = self.evidence_conn.execute(
            """
            INSERT OR IGNORE INTO records(
                dataset_id, record_key, evidence_group_id, weight
            ) VALUES (?, ?, ?, ?)
            """,
            (dataset_id, str(record.record_key), group_id, weight),
        )
        row = self.evidence_conn.execute(
            """
            SELECT id FROM records
            WHERE dataset_id=? AND record_key=? AND evidence_group_id=?
            """,
            (dataset_id, str(record.record_key), group_id),
        ).fetchone()
        if row is None:
            raise RuntimeError("Could not allocate mapping evidence record")
        record_id = int(row[0])
        if inserted_record.rowcount == 0:
            previous_weight = self.evidence_conn.execute(
                "SELECT weight FROM records WHERE id=?", (record_id,)
            ).fetchone()[0]
            actual_pairs = set(
                self.evidence_conn.execute(
                    "SELECT a_node,b_node FROM edge_evidence WHERE record_id=?",
                    (record_id,),
                )
            )
            expected_pairs = {
                tuple(sorted((left_node, right_node)))
                for left_index, (left_provider, _, left_node) in enumerate(clean_nodes)
                for right_provider, _, right_node in clean_nodes[left_index + 1 :]
                if left_provider != right_provider
            }
            if previous_weight != weight or actual_pairs != expected_pairs:
                raise ValueError(
                    f"Conflicting duplicate evidence key: {record.record_key!r}"
                )
            return False

        inserted = False
        for left_index, (left_provider, _left_external_id, left_node) in enumerate(
            clean_nodes
        ):
            for right_provider, _right_external_id, right_node in clean_nodes[
                left_index + 1 :
            ]:
                if left_provider == right_provider:
                    continue
                a_node, b_node = sorted((left_node, right_node))
                self.evidence_conn.execute(
                    """
                    INSERT OR IGNORE INTO edge_evidence(record_id, a_node, b_node)
                    VALUES (?, ?, ?)
                    """,
                    (record_id, a_node, b_node),
                )
                inserted = True
        return inserted

    def copy_dataset_from(
        self,
        source_path: Path,
        dataset_name: str,
        *,
        checked_at: str | None = None,
        source_runtime_path: Path | None = None,
    ) -> int:
        """Copy a normalized v3 evidence dataset into a new atomic rebuild."""

        source_path = Path(source_path)
        if not source_path.is_file():
            return 0
        source_uri = source_path.resolve().as_uri() + "?mode=ro"
        paired = False
        runtime_attached = False
        nodes_table = "source_db.nodes"
        edge_table = "source_db.edge_evidence"
        try:
            self.evidence_conn.execute("ATTACH DATABASE ? AS source_db", (source_uri,))
            schema_row = self.evidence_conn.execute(
                """
                SELECT 1 FROM source_db.sqlite_master
                WHERE type IN ('table','view') AND name='records'
                """
            ).fetchone()
            if schema_row is None:
                return 0
            paired = is_paired(self.evidence_conn, "source_db")
            if paired:
                runtime = (
                    Path(source_runtime_path)
                    if source_runtime_path is not None
                    else source_path.with_name("mappings.db")
                )
                if not runtime.is_file():
                    raise RuntimeError(
                        "Paired evidence requires its matching runtime for rebuilding"
                    )
                self.evidence_conn.execute(
                    "ATTACH DATABASE ? AS source_runtime",
                    (runtime.resolve().as_uri() + "?mode=ro",),
                )
                runtime_attached = True
                key = (
                    source_path.resolve(),
                    source_path.stat().st_mtime_ns,
                    runtime.resolve(),
                    runtime.stat().st_mtime_ns,
                )
                # Materialize only a transient lookup of the validated graph
                # nodes, once per source generation. Repeated joins against
                # nested release views otherwise cause expensive planner paths.
                refresh_nodes = key != self._evidence_node_cache_key
                validate_attached_pair(
                    self.evidence_conn,
                    "source_db",
                    "source_runtime",
                    verify_nodes=refresh_nodes,
                )
                if refresh_nodes:
                    self._evidence_node_cache_key = None
                    self.evidence_conn.execute(
                        "DROP TABLE IF EXISTS temp.source_pair_nodes"
                    )
                    self.evidence_conn.execute(
                        "CREATE TEMP TABLE source_pair_nodes("
                        "id INTEGER PRIMARY KEY,provider TEXT NOT NULL,external_id TEXT NOT NULL)"
                    )
                    self.evidence_conn.execute(
                        "INSERT INTO temp.source_pair_nodes SELECT id,provider,external_id FROM source_runtime.nodes"
                    )
                    self.evidence_conn.execute(
                        "CREATE UNIQUE INDEX temp.source_pair_nodes_lookup ON source_pair_nodes(provider,external_id)"
                    )
                    self.evidence_conn.execute(
                        "DROP TABLE IF EXISTS temp.source_pair_members"
                    )
                    if self.evidence_conn.execute(
                        "SELECT 1 FROM source_db.sqlite_master WHERE name='record_node_pairs' AND type IN ('table','view')"
                    ).fetchone():
                        self.evidence_conn.execute(
                            "CREATE TEMP TABLE source_pair_members(record_id INTEGER NOT NULL,node_id INTEGER NOT NULL,PRIMARY KEY(record_id,node_id)) WITHOUT ROWID"
                        )
                        self.evidence_conn.execute(
                            "INSERT INTO temp.source_pair_members SELECT record_id,node_id FROM source_db.record_nodes"
                        )
                    self.evidence_conn.commit()
                    self._evidence_node_cache_key = key
                nodes_table = "temp.source_pair_nodes"
                self.evidence_conn.execute(
                    "CREATE TEMP VIEW source_paired_edges AS "
                    + edge_sql(
                        "source_db",
                        "source_runtime",
                        nodes_relation=nodes_table,
                        members_relation="temp.source_pair_members"
                        if self.evidence_conn.execute(
                            "SELECT 1 FROM temp.sqlite_master WHERE name='source_pair_members'"
                        ).fetchone()
                        else None,
                    )
                )
                edge_table = "temp.source_paired_edges"
            row = self.evidence_conn.execute(
                """
                SELECT id, source_url, importer, license_note, sha256,
                       downloaded_at, record_count
                FROM source_db.datasets WHERE name=?
                """,
                (dataset_name,),
            ).fetchone()
            if row is None:
                return 0
            (
                source_dataset_id,
                source_url,
                importer,
                license_note,
                sha256,
                downloaded_at,
                record_count,
            ) = row
            cursor = self.evidence_conn.execute(
                """
                INSERT INTO datasets(
                    name, source_url, importer, license_note, sha256,
                    downloaded_at, record_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dataset_name,
                    source_url,
                    importer,
                    license_note,
                    sha256,
                    checked_at or downloaded_at,
                    int(record_count or 0),
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("SQLite did not return a copied dataset row ID")
            destination_dataset_id = int(cursor.lastrowid)

            self.evidence_conn.execute(
                """
                INSERT OR IGNORE INTO evidence_groups(name)
                SELECT DISTINCT g.name
                FROM source_db.records AS r
                JOIN source_db.evidence_groups AS g ON g.id=r.evidence_group_id
                WHERE r.dataset_id=?
                """,
                (source_dataset_id,),
            )
            self.evidence_conn.execute(
                f"""
                INSERT OR IGNORE INTO nodes(provider, external_id)
                SELECT n.provider, n.external_id
                FROM {nodes_table} AS n
                JOIN (
                    SELECT ee.a_node AS node_id
                    FROM {edge_table} AS ee
                    JOIN source_db.records AS r ON r.id=ee.record_id
                    JOIN source_db.evidence_groups AS g ON g.id=r.evidence_group_id
                    WHERE r.dataset_id=? AND g.name NOT IN ('wikidata-movie-corroborated','shikimori-worldart-corroborated','exact-title-names-and-facts') AND g.name NOT LIKE 'independent-catalogue:%'
                    UNION
                    SELECT ee.b_node AS node_id
                    FROM {edge_table} AS ee
                    JOIN source_db.records AS r ON r.id=ee.record_id
                    JOIN source_db.evidence_groups AS g ON g.id=r.evidence_group_id
                    WHERE r.dataset_id=? AND g.name NOT IN ('wikidata-movie-corroborated','shikimori-worldart-corroborated','exact-title-names-and-facts') AND g.name NOT LIKE 'independent-catalogue:%'
                ) AS used ON used.node_id=n.id
                ORDER BY n.id
                """,
                (source_dataset_id, source_dataset_id),
            )
            self.evidence_conn.execute(
                """
                INSERT INTO records(dataset_id, record_key, evidence_group_id, weight)
                SELECT ?, sr.record_key, dg.id, sr.weight
                FROM source_db.records AS sr
                JOIN source_db.evidence_groups AS sg ON sg.id=sr.evidence_group_id
                JOIN evidence_groups AS dg ON dg.name=sg.name
                WHERE sr.dataset_id=? AND sg.name NOT IN ('wikidata-movie-corroborated','shikimori-worldart-corroborated','exact-title-names-and-facts') AND sg.name NOT LIKE 'independent-catalogue:%'
                ORDER BY sr.id
                """,
                (destination_dataset_id, source_dataset_id),
            )
            self.evidence_conn.execute(
                f"""
                INSERT OR IGNORE INTO edge_evidence(record_id, a_node, b_node)
                SELECT
                    dr.id,
                    CASE WHEN da.id < db.id THEN da.id ELSE db.id END,
                    CASE WHEN da.id < db.id THEN db.id ELSE da.id END
                FROM {edge_table} AS se
                JOIN source_db.records AS sr ON sr.id=se.record_id
                JOIN source_db.evidence_groups AS sg ON sg.id=sr.evidence_group_id
                JOIN evidence_groups AS dg ON dg.name=sg.name
                JOIN records AS dr
                  ON dr.dataset_id=?
                 AND dr.record_key=sr.record_key
                 AND dr.evidence_group_id=dg.id
                JOIN {nodes_table} AS sa ON sa.id=se.a_node
                JOIN {nodes_table} AS sb ON sb.id=se.b_node
                JOIN nodes AS da
                  ON da.provider=sa.provider AND da.external_id=sa.external_id
                JOIN nodes AS db
                  ON db.provider=sb.provider AND db.external_id=sb.external_id
                WHERE sr.dataset_id=? AND sg.name NOT IN ('wikidata-movie-corroborated','shikimori-worldart-corroborated','exact-title-names-and-facts') AND sg.name NOT LIKE 'independent-catalogue:%'
                """,
                (destination_dataset_id, source_dataset_id),
            )
            if has(self.evidence_conn, "identifier_only_observations", "source_db"):
                self.evidence_conn.execute(
                    """
                    INSERT OR IGNORE INTO evidence_groups(name)
                    SELECT DISTINCT g.name FROM source_db.identifier_only_observations o
                    JOIN source_db.evidence_groups g ON g.id=o.evidence_group_id
                    WHERE o.dataset_id=?
                """,
                    (source_dataset_id,),
                )
                self.evidence_conn.execute(
                    f"""
                    INSERT OR IGNORE INTO nodes(provider,external_id)
                    SELECT DISTINCT n.provider,n.external_id
                    FROM source_db.identifier_only_observations o JOIN {nodes_table} n ON n.id=o.node_id
                    WHERE o.dataset_id=?
                """,
                    (source_dataset_id,),
                )
                self.evidence_conn.execute(
                    f"""
                    INSERT INTO identifier_only_observations
                    SELECT ?,o.record_key,g.id,n.id,o.weight
                    FROM source_db.identifier_only_observations o
                    JOIN source_db.evidence_groups sg ON sg.id=o.evidence_group_id
                    JOIN evidence_groups g ON g.name=sg.name
                    JOIN {nodes_table} sn ON sn.id=o.node_id
                    JOIN nodes n ON n.provider=sn.provider AND n.external_id=sn.external_id
                    WHERE o.dataset_id=?
                """,
                    (destination_dataset_id, source_dataset_id),
                )
            copied = int(
                self.evidence_conn.execute(
                    "SELECT COUNT(*) FROM records WHERE dataset_id=?",
                    (destination_dataset_id,),
                ).fetchone()[0]
            )
            self.evidence_conn.execute(
                "UPDATE datasets SET record_count=? WHERE id=?",
                (copied, destination_dataset_id),
            )
            self.evidence_conn.commit()
            self._node_cache.clear()
            self._group_cache.clear()
            return copied
        except sqlite3.OperationalError:
            self.evidence_conn.rollback()
            if paired:
                raise
            return 0
        finally:
            if runtime_attached:
                self.evidence_conn.execute(
                    "DROP VIEW IF EXISTS temp.source_paired_edges"
                )
                self.evidence_conn.execute("DETACH DATABASE source_runtime")
            try:
                self.evidence_conn.execute("DETACH DATABASE source_db")
            except sqlite3.OperationalError:
                pass

    def refresh_provisional_graph(self) -> None:
        # Supplemental importers only consume graph nodes, edges and conflicts.
        # All records are append-only until the builder is closed. Singleton
        # observations can introduce nodes without adding a mapping record.
        revision = tuple(
            self._evidence_scalar(query)
            for query in (
                "SELECT COALESCE(MAX(id),0) FROM records",
                "SELECT COALESCE(MAX(id),0) FROM nodes",
            )
        )
        if revision == self._provisional_revision:
            logging.info("Provisional graph unchanged; refresh skipped")
            return
        started = time.monotonic()
        previous = self._provisional_revision
        if previous is not None and any(
            new < old for new, old in zip(revision, previous)
        ):
            raise RuntimeError("Intermediate graph requires append-only evidence")
        # A large early source is cheaper to aggregate in one sequential
        # scan than through many indexed point lookups. Small additions use
        # the incremental graph path. No source is reordered.
        if previous is None or revision[0] - previous[0] > max(1, previous[0]) // 4:
            mode = "full"
            self._materialize_graph()
            self.conn.execute("ANALYZE")
            self.conn.commit()
        else:
            mode = "delta"
            self._refresh_changed_pairs(*previous)
        self._provisional_revision = revision
        logging.info(
            "Provisional graph refreshed (%s) in %.2fs",
            mode,
            time.monotonic() - started,
        )

    def _refresh_changed_pairs(self, previous_record: int, previous_node: int) -> None:
        # This index exists only on the writable staging evidence. The final
        # canonical aggregation does not depend on it.
        self.evidence_conn.execute(
            "CREATE INDEX IF NOT EXISTS staging_edge_pair_idx ON edge_evidence(a_node,b_node,record_id)"
        )
        self.evidence_conn.commit()
        self.conn.execute(
            "ATTACH DATABASE ? AS ev", (self.evidence_path.resolve().as_posix(),)
        )
        try:
            self.conn.execute(
                "INSERT INTO nodes SELECT id,provider,external_id FROM ev.nodes WHERE id>?",
                (previous_node,),
            )
            self.conn.execute("""CREATE TEMP TABLE changed_pairs(
                a_node INTEGER,b_node INTEGER,PRIMARY KEY(a_node,b_node)
            ) WITHOUT ROWID""")
            self.conn.execute(
                "INSERT OR IGNORE INTO changed_pairs SELECT a_node,b_node FROM ev.edge_evidence WHERE record_id>?",
                (previous_record,),
            )
            # Reuse the canonical scoring formula on ALL observations of each
            # touched pair, not just the newly appended evidence.
            self.conn.execute(f"""INSERT OR REPLACE INTO edges
                SELECT p.a_node,p.b_node,{_EDGE_SCORE},{_EDGE_STATUS},
                    COUNT(*),COUNT(DISTINCT r.evidence_group_id),MAX(r.weight)
                FROM changed_pairs p
                CROSS JOIN ev.edge_evidence ee INDEXED BY staging_edge_pair_idx
                    ON ee.a_node=p.a_node AND ee.b_node=p.b_node
                JOIN ev.records r ON r.id=ee.record_id
                GROUP BY p.a_node,p.b_node""")
            self.conn.execute(
                "CREATE TEMP TABLE changed_sources(id INTEGER PRIMARY KEY)"
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO changed_sources SELECT a_node FROM changed_pairs"
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO changed_sources SELECT b_node FROM changed_pairs"
            )
            # With append-only evidence an accepted route cannot disappear.
            # Existing conflicts remain valid; touched directions are
            # re-evaluated against all their accepted neighbors.
            self._build_directional_conflicts(affected=True)
            self.conn.execute("DROP TABLE temp.changed_sources")
            self.conn.execute("DROP TABLE temp.changed_pairs")
            self.conn.commit()
        finally:
            self.conn.execute("DETACH DATABASE ev")

    def _materialize_graph(self) -> None:
        self.evidence_conn.commit()
        self.conn.execute("DELETE FROM conflicts")
        self.conn.execute("DELETE FROM edges")
        self.conn.execute("DELETE FROM nodes")
        self.conn.commit()

        evidence_uri = self.evidence_path.resolve().as_posix()
        self.conn.execute("ATTACH DATABASE ? AS ev", (evidence_uri,))
        try:
            self.conn.execute(
                "INSERT INTO nodes(id, provider, external_id) SELECT id, provider, external_id FROM ev.nodes"
            )
            self.conn.execute(
                f"""
                INSERT INTO edges(
                    a_node, b_node, confidence, status, evidence_count,
                    evidence_group_count, max_weight
                )
                SELECT
                    ee.a_node,
                    ee.b_node,
                    {_EDGE_SCORE} AS confidence,
                    {_EDGE_STATUS} AS status,
                    COUNT(*) AS evidence_count,
                    COUNT(DISTINCT r.evidence_group_id) AS evidence_group_count,
                    MAX(r.weight) AS max_weight
                FROM ev.edge_evidence AS ee
                JOIN ev.records AS r ON r.id=ee.record_id
                GROUP BY ee.a_node, ee.b_node
                """
            )
            self.conn.commit()
        finally:
            self.conn.execute("DETACH DATABASE ev")

        self._build_directional_conflicts()

    def finalize(self, *, built_at: str) -> MappingBuildStats:
        # A finalization always rebuilds from authoritative evidence and runs
        # all original integrity checks, independently of provisional refreshes.
        self._provisional_revision = None
        self.evidence_conn.execute("DROP INDEX IF EXISTS staging_edge_pair_idx")
        self._materialize_graph()

        stats = MappingBuildStats(
            datasets=self._evidence_scalar("SELECT COUNT(*) FROM datasets"),
            records=self._evidence_scalar(
                "SELECT COALESCE(SUM(record_count), 0) FROM datasets"
            ),
            evidence=self._evidence_scalar("SELECT COUNT(*) FROM edge_evidence"),
            edges=self._runtime_scalar("SELECT COUNT(*) FROM edges"),
            accepted_edges=self._runtime_scalar(
                "SELECT COUNT(*) FROM edges WHERE status='accepted'"
            ),
            conflicts=self._runtime_scalar("SELECT COUNT(*) FROM conflicts"),
        )

        runtime_values = {
            "built_at": built_at,
            "build_id": uuid.uuid4().hex,
            "schema_version": str(SCHEMA_VERSION),
            "database_role": "runtime",
            "datasets": str(stats.datasets),
            "records": str(stats.records),
            "evidence": str(stats.evidence),
            "edges": str(stats.edges),
            "accepted_edges": str(stats.accepted_edges),
            "conflicts": str(stats.conflicts),
        }
        evidence_values = dict(runtime_values)
        evidence_values["database_role"] = "evidence"
        for key, value in runtime_values.items():
            self.conn.execute(
                "INSERT OR REPLACE INTO metadata(key, value) VALUES(?, ?)",
                (key, value),
            )
        for key, value in evidence_values.items():
            self.evidence_conn.execute(
                "INSERT OR REPLACE INTO metadata(key, value) VALUES(?, ?)",
                (key, value),
            )

        self.conn.execute("ANALYZE")
        self.evidence_conn.execute("ANALYZE")
        self.conn.commit()
        self.evidence_conn.commit()

        runtime_integrity = self.conn.execute("PRAGMA integrity_check").fetchone()
        if not runtime_integrity or runtime_integrity[0] != "ok":
            raise RuntimeError(
                f"mappings.db integrity check failed: {runtime_integrity}"
            )
        evidence_integrity = self.evidence_conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()
        if not evidence_integrity or evidence_integrity[0] != "ok":
            raise RuntimeError(
                f"mapping evidence database integrity check failed: {evidence_integrity}"
            )
        return stats

    def _build_directional_conflicts(self, *, affected: bool = False) -> None:
        directions = []
        for source, target in (("a_node", "b_node"), ("b_node", "a_node")):
            if affected:
                directions.append(f"""SELECT e.{source},e.{target} FROM changed_sources s
                    CROSS JOIN edges e ON e.{source}=s.id WHERE e.status='accepted'""")
            else:
                directions.append(
                    f"SELECT {source},{target} FROM edges WHERE status='accepted'"
                )
        # Canonical edge pairs and unique provider/ID nodes ensure each
        # directed neighbor occurs once. No temporary copy, DISTINCT or
        # secondary index on the entire directed graph is necessary.
        directed = " UNION ALL ".join(directions)
        read_cursor = self.conn.execute(f"""
            WITH directed(source_node,target_node) AS ({directed})
            SELECT d.source_node,n.provider,GROUP_CONCAT(n.external_id,char(31))
            FROM directed d JOIN nodes n ON n.id=d.target_node
            GROUP BY d.source_node,n.provider
            HAVING COUNT(*) > 1
            ORDER BY d.source_node,n.provider
        """)
        write_cursor = self.conn.cursor()
        while True:
            row = read_cursor.fetchone()
            if row is None:
                break
            source_node, target_provider, packed = row
            candidates = sorted(
                {value for value in str(packed or "").split(chr(31)) if value}
            )
            write_cursor.execute(
                """
                INSERT OR REPLACE INTO conflicts(
                    source_node, target_provider, candidate_ids_json, reason
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    int(source_node),
                    str(target_provider),
                    json.dumps(candidates, ensure_ascii=False),
                    "multiple accepted target IDs",
                ),
            )
        self.conn.commit()

    def _runtime_scalar(self, query: str) -> int:
        row = self.conn.execute(query).fetchone()
        return int(row[0] if row else 0)

    def _evidence_scalar(self, query: str) -> int:
        row = self.evidence_conn.execute(query).fetchone()
        return int(row[0] if row else 0)

    def close(self) -> None:
        self.evidence_conn.close()
        self.conn.close()

    def __enter__(self) -> "MappingDatabaseBuilder":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class MappingDatabase:
    """Read-only runtime mappings database metadata view."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else mappings_db_path()

    @property
    def available(self) -> bool:
        return self.path.is_file()

    def _connect(self) -> sqlite3.Connection:
        uri = f"file:{self.path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA temp_store=FILE")
        return conn

    def metadata(self) -> dict[str, str]:
        if not self.available:
            return {}
        with closing(self._connect()) as conn:
            return {
                str(key): str(value)
                for key, value in conn.execute(
                    "SELECT key, value FROM metadata ORDER BY key"
                )
            }
