"""Lossless pair + overflow membership for published evidence."""

from __future__ import annotations

import sqlite3

MEMBERSHIP_STORAGE = "inline-node-pair-v1"


def pack_membership(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE record_node_pairs(
        record_id INTEGER PRIMARY KEY REFERENCES records_packed(id),
        a_node INTEGER NOT NULL,b_node INTEGER NOT NULL,CHECK(a_node<b_node))""")
    conn.execute("""INSERT INTO record_node_pairs
        SELECT record_id,min(node_id),min(CASE WHEN rn=2 THEN node_id END)
        FROM (SELECT record_id,node_id,row_number() OVER(PARTITION BY record_id ORDER BY node_id) rn
              FROM record_nodes)
        GROUP BY record_id HAVING count(*)>=2""")
    conn.execute("""CREATE TABLE record_node_tail(
        record_id INTEGER NOT NULL REFERENCES records_packed(id),
        node_id INTEGER NOT NULL,PRIMARY KEY(record_id,node_id)) WITHOUT ROWID""")
    conn.execute("""INSERT INTO record_node_tail
        SELECT m.record_id,m.node_id FROM record_nodes m
        LEFT JOIN record_node_pairs p USING(record_id)
        WHERE p.record_id IS NULL OR m.node_id>p.b_node""")
    decoded = (
        "SELECT record_id,a_node AS node_id FROM record_node_pairs "
        "UNION ALL SELECT record_id,b_node FROM record_node_pairs "
        "UNION ALL SELECT record_id,node_id FROM record_node_tail"
    )
    if (
        conn.execute("SELECT COUNT(*) FROM record_nodes").fetchone()
        != conn.execute(f"SELECT COUNT(*) FROM ({decoded})").fetchone()
    ):
        raise RuntimeError("Membership row count changed")
    for a, b in (
        ("SELECT * FROM record_nodes", decoded),
        (decoded, "SELECT * FROM record_nodes"),
    ):
        if conn.execute(
            f"SELECT * FROM ({a}) EXCEPT SELECT * FROM ({b}) LIMIT 1"
        ).fetchone():
            raise RuntimeError("Membership contents changed")
    # Inline the common pair into its existing record row. This eliminates
    # a second B-tree with one row per record; the logical pair view remains.
    conn.execute("ALTER TABLE records_packed ADD COLUMN node_a INTEGER")
    conn.execute("""ALTER TABLE records_packed ADD COLUMN node_b INTEGER
        CHECK((node_a IS NULL AND node_b IS NULL) OR
              (node_a IS NOT NULL AND node_b IS NOT NULL AND node_a<node_b))""")
    conn.execute("""UPDATE records_packed SET (node_a,node_b)=(
        SELECT a_node,b_node FROM record_node_pairs p WHERE p.record_id=records_packed.id)""")
    inline = "SELECT id AS record_id,node_a AS a_node,node_b AS b_node FROM records_packed WHERE node_a IS NOT NULL"
    for a, b in (
        ("SELECT * FROM record_node_pairs", inline),
        (inline, "SELECT * FROM record_node_pairs"),
    ):
        if conn.execute(
            f"SELECT * FROM ({a}) EXCEPT SELECT * FROM ({b}) LIMIT 1"
        ).fetchone():
            raise RuntimeError("Inline node pair contents changed")
    conn.execute("DROP TABLE record_node_pairs")
    conn.execute("CREATE VIEW record_node_pairs AS " + inline)
    conn.execute("DROP TABLE record_nodes")
    conn.execute("CREATE VIEW record_nodes AS " + decoded)


def packed_edge_sql(schema: str, nodes: str) -> str:
    """Four disjoint, indexed branches avoid self-joining a UNION view."""
    pair = f"{schema}.record_node_pairs"
    tail = f"{schema}.record_node_tail"
    branches = [
        ("p.record_id", "p.a_node", "p.b_node", f"{pair} p"),
        (
            "p.record_id",
            "p.a_node",
            "t.node_id",
            f"{pair} p JOIN {tail} t ON t.record_id=p.record_id",
        ),
        (
            "p.record_id",
            "p.b_node",
            "t.node_id",
            f"{pair} p JOIN {tail} t ON t.record_id=p.record_id",
        ),
        (
            "l.record_id",
            "l.node_id",
            "r.node_id",
            f"{tail} l JOIN {tail} r ON r.record_id=l.record_id AND r.node_id>l.node_id",
        ),
    ]
    return " UNION ALL ".join(
        f"SELECT {record} AS record_id,{a} AS a_node,{b} AS b_node FROM {relation} "
        f"JOIN {nodes} na ON na.id={a} JOIN {nodes} nb ON nb.id={b} WHERE na.provider<>nb.provider"
        for record, a, b, relation in branches
    )
