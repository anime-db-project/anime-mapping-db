"""ID-level source attribution, separate from graph equivalence evidence."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

PROVENANCE_PROFILE = "observed-source-membership-v1"

ONLY_DDL = """CREATE TABLE identifier_only_observations(
    dataset_id INTEGER NOT NULL REFERENCES datasets(id),
    record_key TEXT NOT NULL,
    evidence_group_id INTEGER NOT NULL REFERENCES evidence_groups(id),
    node_id INTEGER NOT NULL,
    weight INTEGER NOT NULL,
    PRIMARY KEY(dataset_id,record_key,evidence_group_id,node_id)) WITHOUT ROWID"""


def has(conn, name, schema="main"):
    return (
        conn.execute(
            f"SELECT 1 FROM {schema}.sqlite_master WHERE name=? AND type IN ('table','view')",
            (name,),
        ).fetchone()
        is not None
    )


def create_source_registry(runtime: Path, evidence: Path) -> None:
    """Reuse the existing compressed catalogue membership sets, not another copy."""
    with closing(sqlite3.connect(runtime)) as conn:
        with closing(
            sqlite3.connect(evidence.resolve().as_uri() + "?mode=ro", uri=True)
        ) as ev:
            conn.execute("DROP VIEW IF EXISTS identifier_provenance")
            conn.execute("DROP TABLE IF EXISTS source_registry")
            conn.execute("""CREATE TABLE source_registry(
                name TEXT PRIMARY KEY, source_url TEXT, importer TEXT, license_note TEXT,
                sha256 TEXT, downloaded_at TEXT, attribution_kind TEXT NOT NULL
            ) WITHOUT ROWID""")
            conn.executemany(
                "INSERT INTO source_registry VALUES(?,?,?,?,?,?,'dataset')",
                ev.execute(
                    "SELECT name,source_url,importer,license_note,sha256,downloaded_at FROM datasets"
                ),
            )
            if not has(conn, "title_catalogue_ids"):
                # Small standalone builder users need provenance too. The
                # normal updater already supplies compact catalogue memberships.
                conn.execute("""CREATE TABLE title_catalogue_ids(
                    provider TEXT NOT NULL,external_id TEXT NOT NULL,dataset TEXT NOT NULL,
                    PRIMARY KEY(provider,external_id,dataset)) WITHOUT ROWID""")
                from anime_mapping_db.storage.registry import retain_evidence_ids

                if has(ev, "edge_evidence") and has(ev, "nodes"):
                    retain_evidence_ids(conn, ev)
            if has(conn, "title_catalogue_ids"):
                conn.execute("""INSERT OR IGNORE INTO source_registry(name,attribution_kind)
                    SELECT DISTINCT dataset,'reported_label' FROM title_catalogue_ids""")
                conn.execute("""CREATE VIEW identifier_provenance AS
                    SELECT c.provider,c.external_id,c.dataset AS source_name,s.attribution_kind
                    FROM title_catalogue_ids c JOIN source_registry s ON s.name=c.dataset""")
            else:
                conn.execute("""CREATE VIEW identifier_provenance AS SELECT
                    CAST(NULL AS TEXT) provider,CAST(NULL AS TEXT) external_id,
                    CAST(NULL AS TEXT) source_name,CAST(NULL AS TEXT) attribution_kind WHERE 0""")
            conn.execute(
                "INSERT OR REPLACE INTO metadata VALUES('provenance_profile',?)",
                (PROVENANCE_PROFILE,),
            )
            conn.commit()


def observation_view(conn):
    """Expose actual record-level observations, never infer independent origins."""
    if not has(conn, "records"):
        return
    members = (
        "SELECT record_id,node_id FROM main.record_nodes"
        if has(conn, "record_nodes")
        else "SELECT record_id,a_node AS node_id FROM main.edge_evidence UNION SELECT record_id,b_node FROM main.edge_evidence"
    )
    query = f"""SELECT n.provider,n.external_id,d.name AS dataset,r.record_key,g.name AS evidence_group,r.weight,
        CASE WHEN g.name IN ('wikidata-movie-corroborated','shikimori-worldart-corroborated') THEN 'derived_mapping' ELSE 'mapping_record' END AS observation_kind
        FROM ({members}) m JOIN main.records r ON r.id=m.record_id
        JOIN nodes n ON n.id=m.node_id JOIN main.datasets d ON d.id=r.dataset_id
        JOIN main.evidence_groups g ON g.id=r.evidence_group_id"""
    if has(conn, "identifier_only_observations"):
        query += """ UNION ALL SELECT n.provider,n.external_id,d.name,o.record_key,g.name,o.weight,'identifier_only'
            FROM main.identifier_only_observations o JOIN nodes n ON n.id=o.node_id
            JOIN main.datasets d ON d.id=o.dataset_id JOIN main.evidence_groups g ON g.id=o.evidence_group_id"""
    conn.execute("CREATE TEMP VIEW identifier_observations AS " + query)
