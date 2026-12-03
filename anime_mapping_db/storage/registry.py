"""Complete identity inventory, with graph membership distinct from scoped claims."""

from __future__ import annotations

import sqlite3


def finalize_registry(conn: sqlite3.Connection, *, runtime: bool) -> None:
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_url_parts'"
    ).fetchone():
        conn.execute(
            "INSERT OR IGNORE INTO title_catalogue_ids SELECT provider,external_id,dataset FROM title_url_parts"
        )
    conn.executescript("""
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT provider, external_id, dataset FROM title_names;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT provider, external_id, dataset FROM title_catalogue_references;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT target_provider, target_id, dataset FROM title_catalogue_references;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT namespace, external_id, dataset FROM identifier_aliases;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT canonical_provider, canonical_id, dataset FROM identifier_aliases;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT namespace, external_id, dataset FROM identifier_labels;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT source_provider, source_id, source_provider FROM source_references;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT target_provider, target_id, source_provider FROM source_references;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT 'kodik', material_id, 'kodik' FROM kodik_material_ids;
        INSERT OR IGNORE INTO title_catalogue_ids
            SELECT 'kodik_translation', translation_id, 'kodik' FROM kodik_translation_types;
        INSERT OR IGNORE INTO identifier_namespaces
            SELECT DISTINCT provider, provider, 'unverified_title_scope', 'many'
            FROM title_catalogue_ids;
    """)
    if not runtime:
        return
    conn.executescript("""
        CREATE VIEW IF NOT EXISTS identifier_registry AS
            SELECT provider, external_id FROM title_catalogue_ids
            UNION SELECT provider, external_id FROM nodes;
        CREATE VIEW IF NOT EXISTS identifier_status AS
            SELECT i.provider, i.external_id, e.anchor_id,
                CASE
                    WHEN EXISTS (SELECT 1 FROM conflicts c WHERE c.source_node=n.id)
                    THEN 'conflicting'
                    WHEN e.anchor_id IS NOT NULL AND EXISTS (
                        SELECT 1 FROM entity_nodes peer
                        WHERE peer.entity_id=en.entity_id AND peer.node_id<>n.id
                    ) THEN 'mapped'
                    WHEN (SELECT COUNT(*) FROM identifier_aliases a
                        WHERE a.namespace=i.provider AND a.external_id=i.external_id)>1
                    THEN 'ambiguous_alias'
                    WHEN EXISTS (SELECT 1 FROM source_references r
                        WHERE r.target_provider=i.provider AND r.target_id=i.external_id)
                    OR EXISTS (SELECT 1 FROM title_catalogue_references r
                        WHERE r.target_provider=i.provider AND r.target_id=i.external_id)
                    THEN 'scoped_reference'
                    ELSE 'unmatched'
                END AS status,
                EXISTS (SELECT 1 FROM title_names t WHERE t.provider=i.provider
                    AND t.external_id=i.external_id) AS has_names
            FROM identifier_registry i
            LEFT JOIN nodes n ON n.provider=i.provider AND n.external_id=i.external_id
            LEFT JOIN entity_nodes en ON en.node_id=n.id
            LEFT JOIN entities e ON e.entity_id=en.entity_id;
    """)


def retain_evidence_ids(
    runtime: sqlite3.Connection, evidence: sqlite3.Connection
) -> None:
    """Retain source membership for all actual imported evidence records."""
    runtime.executemany(
        "INSERT OR IGNORE INTO title_catalogue_ids VALUES (?,?,?)",
        evidence.execute("""
            WITH membership AS (
                SELECT record_id, a_node AS node_id FROM edge_evidence
                UNION SELECT record_id, b_node FROM edge_evidence
            )
            SELECT DISTINCT n.provider,n.external_id,d.name
            FROM membership m JOIN nodes n ON n.id=m.node_id
            JOIN records r ON r.id=m.record_id JOIN datasets d ON d.id=r.dataset_id
        """),
    )

    if evidence.execute(
        "SELECT 1 FROM sqlite_master WHERE name='identifier_only_observations'"
    ).fetchone():
        runtime.executemany(
            "INSERT OR IGNORE INTO title_catalogue_ids VALUES (?,?,?)",
            evidence.execute("""SELECT DISTINCT n.provider,n.external_id,d.name
                FROM identifier_only_observations o JOIN nodes n ON n.id=o.node_id
                JOIN datasets d ON d.id=o.dataset_id"""),
        )
