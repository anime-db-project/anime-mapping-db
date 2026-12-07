"""Lossless release-only encoding of scope and title text dictionaries."""

from __future__ import annotations

import sqlite3

from anime_mapping_db.storage.identity_storage import (
    _assert_same,
    graph_fk_parent,
    identity_fk_parent,
)


def _table(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _replace(conn, table, decoded):
    _assert_same(conn, f"SELECT * FROM {table}", decoded, table)
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"CREATE VIEW {table} AS {decoded}")


def compact_scoped_links(conn):
    if not (
        _table(conn, "scoped_anchor_link_claims")
        and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='metadata_identity_dictionary' AND type IN ('table','view')"
        ).fetchone()
    ):
        return
    conn.execute("""CREATE TABLE scoped_claim_dictionary(
        id INTEGER PRIMARY KEY,lineage TEXT NOT NULL,relation_scope TEXT NOT NULL,
        UNIQUE(lineage,relation_scope))""")
    conn.execute("""INSERT INTO scoped_claim_dictionary(lineage,relation_scope)
        SELECT DISTINCT lineage,relation_scope FROM scoped_anchor_link_claims ORDER BY 1,2""")
    conn.execute(f"""CREATE TABLE scoped_anchor_link_claims_packed(
        identity_id INTEGER NOT NULL REFERENCES {identity_fk_parent(conn)}(id),
        anchor_id INTEGER NOT NULL,
        claim_id INTEGER NOT NULL REFERENCES scoped_claim_dictionary(id),
        PRIMARY KEY(identity_id,anchor_id,claim_id)) WITHOUT ROWID""")
    conn.execute("""INSERT INTO scoped_anchor_link_claims_packed
        SELECT i.id,s.anchor_id,d.id FROM scoped_anchor_link_claims s
        JOIN metadata_identity_dictionary i USING(provider,external_id)
        JOIN scoped_claim_dictionary d USING(lineage,relation_scope)""")
    conn.execute(
        "CREATE INDEX scoped_claims_packed_reverse ON scoped_anchor_link_claims_packed(anchor_id,identity_id)"
    )
    _replace(
        conn,
        "scoped_anchor_link_claims",
        """SELECT i.provider,i.external_id,p.anchor_id,d.lineage,d.relation_scope
        FROM scoped_anchor_link_claims_packed p
        JOIN metadata_identity_dictionary i ON i.id=p.identity_id
        JOIN scoped_claim_dictionary d ON d.id=p.claim_id""",
    )


def compact_ambiguity_claims(conn):
    if not _table(conn, "ambiguity_scope_claims"):
        return
    for name, columns in (
        ("ambiguity_scope_dictionary", "a_scope,b_scope"),
        ("ambiguity_range_dictionary", "a_ranges,b_ranges"),
    ):
        a, b = columns.split(",")
        conn.execute(
            f"CREATE TABLE {name}(id INTEGER PRIMARY KEY,{a} TEXT NOT NULL,{b} TEXT NOT NULL,UNIQUE({columns}))"
        )
        conn.execute(
            f"INSERT INTO {name}({columns}) SELECT DISTINCT {columns} FROM ambiguity_scope_claims ORDER BY 1,2"
        )
    parent = graph_fk_parent(conn)
    conn.execute(f"""CREATE TABLE ambiguity_scope_claims_packed(
        a_node INTEGER NOT NULL REFERENCES {parent}(id),
        b_node INTEGER NOT NULL REFERENCES {parent}(id),
        dataset INTEGER NOT NULL REFERENCES ambiguity_source_snapshots(dataset),
        scope_id INTEGER NOT NULL REFERENCES ambiguity_scope_dictionary(id),
        range_id INTEGER NOT NULL REFERENCES ambiguity_range_dictionary(id),
        CHECK(a_node<b_node),
        PRIMARY KEY(a_node,b_node,dataset,scope_id)) WITHOUT ROWID""")
    conn.execute("""INSERT INTO ambiguity_scope_claims_packed
        SELECT c.a_node,c.b_node,c.dataset,s.id,r.id FROM ambiguity_scope_claims c
        JOIN ambiguity_scope_dictionary s USING(a_scope,b_scope)
        JOIN ambiguity_range_dictionary r USING(a_ranges,b_ranges)""")
    conn.execute(
        "CREATE INDEX ambiguity_claims_packed_reverse ON ambiguity_scope_claims_packed(b_node,a_node)"
    )
    _replace(
        conn,
        "ambiguity_scope_claims",
        """SELECT c.a_node,c.b_node,c.dataset,s.a_scope,s.b_scope,r.a_ranges,r.b_ranges
        FROM ambiguity_scope_claims_packed c
        JOIN ambiguity_scope_dictionary s ON s.id=c.scope_id
        JOIN ambiguity_range_dictionary r ON r.id=c.range_id""",
    )


def compact_normalized_text(conn):
    if not _table(conn, "metadata_text_dictionary"):
        return
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='metadata_text_dictionary'"
    ).fetchone()[0]
    if "coalesce(normalized_override,lower(name))" in ddl:
        return
    legacy = conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        conn.execute(
            "ALTER TABLE metadata_text_dictionary RENAME TO original_text_dictionary"
        )
        conn.execute("""CREATE TABLE metadata_text_dictionary(
            id INTEGER PRIMARY KEY,name TEXT NOT NULL,
            normalized_override TEXT,
            normalized_name TEXT GENERATED ALWAYS AS (coalesce(normalized_override,lower(name))) VIRTUAL NOT NULL)""")
        # Only omit the normalized string when SQLite's ASCII lowercase is
        # byte-identical to the already computed Unicode normalization.
        # All other normalization (casefolding, accents, punctuation, NFKC)
        # keeps its exact stored value.
        conn.execute("""INSERT INTO metadata_text_dictionary(id,name,normalized_override)
            SELECT id,name,CASE WHEN lower(name)=normalized_name THEN NULL ELSE normalized_name END
            FROM original_text_dictionary""")
        _assert_same(
            conn,
            "SELECT id,name,normalized_name FROM original_text_dictionary",
            "SELECT id,name,normalized_name FROM metadata_text_dictionary",
            "text dictionary",
        )
        conn.execute("DROP TABLE original_text_dictionary")
        conn.execute(
            "CREATE INDEX metadata_text_search ON metadata_text_dictionary(normalized_name)"
        )
    finally:
        conn.execute(f"PRAGMA legacy_alter_table={legacy}")


def compact_scopes_and_text(conn):
    if conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError("Requires a disposable release connection")
    conn.execute("SAVEPOINT compact_scopes")
    try:
        compact_scoped_links(conn)
        compact_ambiguity_claims(conn)
        compact_normalized_text(conn)
        if errors := conn.execute("PRAGMA foreign_key_check").fetchmany(5):
            raise RuntimeError(f"Scope compaction foreign keys failed: {errors}")
    except BaseException:
        conn.execute("ROLLBACK TO compact_scopes")
        raise
    finally:
        conn.execute("RELEASE compact_scopes")


def drop_compact_scope(conn, view, tables):
    """Allow explicit index refresh on compact databases without stale views."""
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name=? AND type='view'", (view,)
    ).fetchone():
        conn.execute(f"DROP VIEW {view}")
        for table in tables:
            conn.execute(f"DROP TABLE IF EXISTS {table}")
