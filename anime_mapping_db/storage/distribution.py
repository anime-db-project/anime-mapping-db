from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from anime_mapping_db.identifier_types import TABLES, create_identifier_tables
from anime_mapping_db.source_identity import create_source_views
from anime_mapping_db.storage.metadata_storage import (
    compact_catalogue_memberships,
    compact_metadata,
    compact_name_claims,
)
from anime_mapping_db.storage.graph_storage import compact_edges
from anime_mapping_db.storage.conflict_storage import compact_conflict_reason
from anime_mapping_db.storage.identity_storage import (
    compact_identities,
    compact_native_ids,
)
from anime_mapping_db.storage.scope_storage import compact_scopes_and_text
from anime_mapping_db.storage.url_storage import compact_url_reverse
from anime_mapping_db.title_names import create_title_names
from anime_mapping_db.title_urls import create_url_tables
from anime_mapping_db.collectors.title_catalogues import create_catalogue_tables
from anime_mapping_db.collectors.kodik import create_kodik_tables
from anime_mapping_db.work_catalogue import create_work_tables, FORMATS

STORAGE_PROFILE = "compact-v16"


def _verify(path: Path) -> None:
    with closing(sqlite3.connect(path, timeout=30.0)) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed for {path}: {integrity}")
        foreign_keys = conn.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_keys:
            raise RuntimeError(
                f"SQLite foreign key check failed for {path}: {foreign_keys[:5]}"
            )


BUILD_ONLY_OBJECTS = (
    "work_match_facts",
    "work_match_facts_packed",
    "metadata_work_fact_dictionary",
)


def strip_matching_facts(conn):
    """Discard legacy persisted matching inputs from a distribution copy.

    New builds keep them in TEMP only. Dropping legacy tables/views before
    compaction and VACUUM ensures their bytes do not survive in free pages.
    """
    if conn.execute(
        "SELECT 1 FROM main.sqlite_master WHERE name='work_match_facts' AND type IN ('table','view')"
    ).fetchone():
        # Older writable or compact databases expose this logical view.
        # Preserve only valid source-attributed format claims.
        conn.execute("""CREATE TABLE IF NOT EXISTS work_formats(
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            format TEXT NOT NULL, dataset TEXT NOT NULL,
            PRIMARY KEY(provider,external_id,format,dataset)
        ) WITHOUT ROWID""")
        conn.executemany(
            "INSERT OR IGNORE INTO work_formats VALUES(?,?,?,?)",
            (
                row
                for row in conn.execute(
                    "SELECT DISTINCT provider,external_id,format,dataset FROM main.work_match_facts"
                )
                if row[2] in FORMATS
            ),
        )
    for name in BUILD_ONLY_OBJECTS:
        row = conn.execute(
            "SELECT type FROM main.sqlite_master WHERE name=?", (name,)
        ).fetchone()
        if row is not None:
            kind = row[0]
            if kind not in {"table", "view"}:
                raise RuntimeError(f"Unexpected build-only object: {name}")
            conn.execute(f'DROP {kind.upper()} main."{name}"')


def assert_no_matching_facts(conn):
    present = conn.execute(
        "SELECT name FROM main.sqlite_master WHERE name IN (?,?,?)",
        BUILD_ONLY_OBJECTS,
    ).fetchall()
    if present:
        raise RuntimeError(f"Build-only matching data leaked into release: {present}")


def compact_runtime_database(source: Path, destination: Path) -> None:
    """Materialize the read-optimized runtime distribution database.

    The writable graph stays in staging. The release stores a metric dictionary
    and a pair-keyed packed graph with a reverse index; the edges view preserves
    all seven original columns and supports both lookup directions.
    """

    source = Path(source)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() == destination.resolve():
        raise ValueError("runtime distribution destination must differ from source")
    shutil.copy2(source, destination)

    with closing(sqlite3.connect(destination, timeout=30.0)) as conn:
        strip_matching_facts(conn)
        compact_edges(conn)
        conn.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES('storage_profile', ?)",
            (STORAGE_PROFILE,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES('edge_lookup_layout', 'metric-dictionary-plus-reverse')"
        )
        compact_metadata(conn)
        compact_catalogue_memberships(conn)
        compact_name_claims(conn)
        compact_identities(conn)
        compact_scopes_and_text(conn)
        compact_native_ids(conn)
        compact_url_reverse(conn)
        compact_conflict_reason(conn)
        create_source_views(conn)
        assert_no_matching_facts(conn)
        conn.execute("ANALYZE")
        conn.commit()
        conn.execute("VACUUM")

    _verify(destination)


def compact_evidence_database(source: Path, destination: Path) -> None:
    """Materialize a lossless compact provenance distribution database.

    Build-time ``records`` uniqueness is already audited before packaging, so the
    distribution copy does not need the ~34 MiB composite UNIQUE B-tree.  Likewise,
    pairwise edge evidence is exactly reconstructible from the set of nodes present
    in each source record.  ``record_nodes`` stores that normalized membership and
    a compatibility ``edge_evidence`` view exposes the original rows unchanged.
    """

    source = Path(source)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() == destination.resolve():
        raise ValueError("evidence distribution destination must differ from source")
    destination.unlink(missing_ok=True)

    with closing(sqlite3.connect(destination, timeout=60.0)) as conn:
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=FILE")
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.executescript(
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
                weight INTEGER NOT NULL
            );

            CREATE INDEX records_dataset_idx ON records(dataset_id);

            CREATE TABLE record_nodes (
                record_id INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
                node_id INTEGER NOT NULL REFERENCES nodes(id),
                PRIMARY KEY(record_id, node_id)
            ) WITHOUT ROWID;

            CREATE VIEW edge_evidence AS
            SELECT
                left_node.record_id AS record_id,
                left_node.node_id AS a_node,
                right_node.node_id AS b_node
            FROM record_nodes AS left_node
            JOIN record_nodes AS right_node
              ON right_node.record_id=left_node.record_id
             AND right_node.node_id>left_node.node_id
            JOIN nodes AS left_identity ON left_identity.id=left_node.node_id
            JOIN nodes AS right_identity ON right_identity.id=right_node.node_id
            WHERE left_identity.provider<>right_identity.provider;
            """
        )
        conn.execute("ATTACH DATABASE ? AS source_db", (source.resolve().as_posix(),))
        try:
            for table in (
                "metadata",
                "datasets",
                "nodes",
                "evidence_groups",
                "records",
            ):
                columns = [
                    str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")
                ]
                packed = ", ".join(columns)
                conn.execute(
                    f"INSERT INTO {table}({packed}) SELECT {packed} FROM source_db.{table}"
                )
            conn.execute(
                """
                INSERT INTO record_nodes(record_id, node_id)
                SELECT record_id, a_node FROM source_db.edge_evidence
                UNION
                SELECT record_id, b_node FROM source_db.edge_evidence
                """
            )
            create_identifier_tables(conn)
            create_title_names(conn)
            create_url_tables(conn)
            create_catalogue_tables(conn)
            create_kodik_tables(conn)
            create_work_tables(conn)
            for table in (
                *TABLES,
                "title_names",
                "title_url_parts",
                "manual_url_domains",
                "manual_provider_origins",
                "manual_title_templates",
                "source_link_urls",
                "source_link_claims",
                "work_relation_claims",
                "work_formats",
                "work_resource_claims",
                "work_entity_names",
                "title_catalogue_ids",
                "title_catalogue_references",
                "kodik_translation_types",
                "kodik_material_ids",
            ):
                if conn.execute(
                    "SELECT 1 FROM source_db.sqlite_master WHERE type IN ('table','view') AND name=?",
                    (table,),
                ).fetchone():
                    conn.execute(
                        f"INSERT OR REPLACE INTO {table} SELECT * FROM source_db.{table}"
                    )
            source_records = int(
                conn.execute("SELECT COUNT(*) FROM source_db.records").fetchone()[0]
            )
            source_evidence = int(
                conn.execute("SELECT COUNT(*) FROM source_db.edge_evidence").fetchone()[
                    0
                ]
            )
            compact_records = int(
                conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            )
            compact_evidence = int(
                conn.execute("SELECT COUNT(*) FROM edge_evidence").fetchone()[0]
            )
            if source_records != compact_records:
                raise RuntimeError(
                    f"evidence record count changed during compaction: {source_records} != {compact_records}"
                )
            if source_evidence != compact_evidence:
                raise RuntimeError(
                    f"edge evidence count changed during compaction: {source_evidence} != {compact_evidence}"
                )
            conn.commit()
        finally:
            conn.execute("DETACH DATABASE source_db")

        conn.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES('storage_profile', ?)",
            (STORAGE_PROFILE,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES('edge_evidence_storage', 'record_nodes-view')"
        )
        compact_metadata(conn)
        compact_catalogue_memberships(conn)
        compact_name_claims(conn)
        create_source_views(conn)
        conn.execute("ANALYZE")
        conn.commit()
        conn.execute("VACUUM")

    _verify(destination)
