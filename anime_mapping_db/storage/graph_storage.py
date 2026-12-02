"""Lossless edge metric dictionary for read-only distributions."""

from __future__ import annotations

import sqlite3

METRICS = "confidence,status,evidence_count,evidence_group_count,max_weight"


def compact_edges(conn: sqlite3.Connection) -> None:
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='edges' AND type='table'"
    ).fetchone():
        return
    conn.execute("SAVEPOINT compact_edges")
    try:
        conn.execute(f"""CREATE TABLE edge_metric_dictionary(
            id INTEGER PRIMARY KEY,
            confidence INTEGER NOT NULL,status TEXT NOT NULL,
            evidence_count INTEGER NOT NULL,evidence_group_count INTEGER NOT NULL,max_weight INTEGER NOT NULL,
            UNIQUE({METRICS}))""")
        conn.execute(
            f"INSERT INTO edge_metric_dictionary({METRICS}) SELECT DISTINCT {METRICS} FROM edges ORDER BY status,confidence,evidence_count,evidence_group_count,max_weight"
        )
        conn.execute("""CREATE TABLE edges_packed(
            a_node INTEGER NOT NULL REFERENCES nodes(id),
            b_node INTEGER NOT NULL REFERENCES nodes(id),
            metric_id INTEGER NOT NULL REFERENCES edge_metric_dictionary(id),
            PRIMARY KEY(a_node,b_node)) WITHOUT ROWID""")
        conn.execute(
            f"INSERT INTO edges_packed SELECT e.a_node,e.b_node,m.id FROM edges e JOIN edge_metric_dictionary m USING({METRICS})"
        )
        # Candidates are <1% of v61; a full reverse index is compact and works
        # for the public view with arbitrary status filters, not only accepted.
        conn.execute("CREATE INDEX edges_packed_reverse ON edges_packed(b_node,a_node)")
        decoded = (
            "SELECT e.a_node,e.b_node,"
            + ",".join("m." + x for x in METRICS.split(","))
            + " FROM edges_packed e JOIN edge_metric_dictionary m ON m.id=e.metric_id"
        )
        if (
            conn.execute("SELECT COUNT(*) FROM edges").fetchone()
            != conn.execute("SELECT COUNT(*) FROM edges_packed").fetchone()
        ):
            raise RuntimeError("Edge row count changed during compaction")
        for a, b in (
            ("SELECT * FROM edges", decoded),
            (decoded, "SELECT * FROM edges"),
        ):
            if conn.execute(f"{a} EXCEPT {b} LIMIT 1").fetchone():
                raise RuntimeError("Edge content changed during compaction")
        conn.execute("DROP TABLE edges")
        conn.execute("CREATE VIEW edges AS " + decoded)
    except BaseException:
        conn.execute("ROLLBACK TO compact_edges")
        raise
    finally:
        conn.execute("RELEASE compact_edges")
