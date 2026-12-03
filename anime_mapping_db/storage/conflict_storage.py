"""Lossless optimization of a homogeneous release conflict reason."""

from __future__ import annotations

import sqlite3

from anime_mapping_db.storage.identity_storage import graph_fk_parent, _assert_same

REASON = "multiple accepted target IDs"


def compact_conflict_reason(conn: sqlite3.Connection) -> None:
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='conflicts' AND type='table'"
    ).fetchone():
        return
    if any(
        row[1] == "reason" and row[6]
        for row in conn.execute("PRAGMA table_xinfo(conflicts)")
    ):
        return
    if conn.execute("SELECT DISTINCT reason FROM conflicts LIMIT 2").fetchall() != [
        (REASON,)
    ]:
        return
    if conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError(
            "Conflict compaction requires a disposable release connection"
        )
    legacy = conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
    conn.execute("PRAGMA legacy_alter_table=ON")
    conn.execute("SAVEPOINT compact_conflicts")
    try:
        conn.execute("ALTER TABLE conflicts RENAME TO original_conflicts")
        parent = graph_fk_parent(conn)
        conn.execute(f"""CREATE TABLE conflicts(
            source_node INTEGER NOT NULL REFERENCES {parent}(id),
            target_provider TEXT NOT NULL,candidate_ids_json TEXT NOT NULL,
            reason TEXT GENERATED ALWAYS AS ('multiple accepted target IDs') VIRTUAL NOT NULL,
            PRIMARY KEY(source_node,target_provider)) WITHOUT ROWID""")
        conn.execute("""INSERT INTO conflicts(source_node,target_provider,candidate_ids_json)
            SELECT source_node,target_provider,candidate_ids_json FROM original_conflicts""")
        _assert_same(
            conn,
            "SELECT * FROM original_conflicts",
            "SELECT * FROM conflicts",
            "conflicts",
        )
        conn.execute("DROP TABLE original_conflicts")
        if errors := conn.execute("PRAGMA foreign_key_check").fetchmany(5):
            raise RuntimeError(f"Conflict compaction foreign keys failed: {errors}")
    except BaseException:
        conn.execute("ROLLBACK TO compact_conflicts")
        raise
    finally:
        conn.execute("RELEASE compact_conflicts")
        conn.execute(f"PRAGMA legacy_alter_table={legacy}")
