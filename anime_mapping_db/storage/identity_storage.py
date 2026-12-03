"""One physical identity dictionary, with explicit graph membership.

Only distribution copies are modified. Graph node numbers are never remapped:
paired evidence and all graph foreign keys depend on those numbers.
"""

from __future__ import annotations

import re
import sqlite3

DICTIONARY = "metadata_identity_dictionary"
MEMBERS = "graph_node_ids"


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def graph_fk_parent(conn: sqlite3.Connection) -> str:
    """Physical FK parent for staging, shared distributions and Core."""
    return MEMBERS if _table(conn, MEMBERS) else "nodes"


def graph_fk_ddl(ddl: str, parent: str) -> str:
    return re.sub(
        r'\bREFERENCES\s+"?(?:nodes|graph_node_ids)"?\s*\(',
        f"REFERENCES {parent}(",
        ddl,
        flags=re.IGNORECASE,
    )


def _assert_same(conn, left, right, label):
    if (
        conn.execute(f"SELECT COUNT(*) FROM ({left})").fetchone()
        != conn.execute(f"SELECT COUNT(*) FROM ({right})").fetchone()
    ):
        raise RuntimeError(f"Identity migration row count changed: {label}")
    for a, b in ((left, right), (right, left)):
        if conn.execute(f"{a} EXCEPT {b} LIMIT 1").fetchone():
            raise RuntimeError(f"Identity migration content changed: {label}")


def _rebuild(conn, table, ddl, projection, joins=""):
    indexes = [
        sql
        for (sql,) in conn.execute(
            "SELECT sql FROM main.sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
            (table,),
        )
    ]
    conn.execute(f"ALTER TABLE {_q(table)} RENAME TO identity_rebuild_old")
    conn.execute(ddl)
    source = f"SELECT {projection} FROM identity_rebuild_old x {joins}"
    conn.execute(f"INSERT INTO {_q(table)} {source}")
    if (
        conn.execute("SELECT COUNT(*) FROM identity_rebuild_old").fetchone()
        != conn.execute(f"SELECT COUNT(*) FROM {_q(table)}").fetchone()
    ):
        raise RuntimeError(f"Missing identity mapping: {table}")
    _assert_same(conn, source, f"SELECT * FROM {_q(table)}", table)
    conn.execute("DROP TABLE identity_rebuild_old")
    for sql in indexes:
        conn.execute(sql)


def compact_identities(conn: sqlite3.Connection) -> None:
    if not (_table(conn, "nodes") and _table(conn, DICTIONARY)):
        return
    if conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError(
            "Identity migration requires the disposable release connection with foreign keys disabled"
        )
    legacy = conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
    conn.execute("PRAGMA legacy_alter_table=ON")
    conn.execute("SAVEPOINT compact_identities")
    try:
        conn.execute(
            "CREATE TABLE shared_identity_new(id INTEGER PRIMARY KEY,provider TEXT NOT NULL,external_id TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO shared_identity_new SELECT id,provider,external_id FROM nodes"
        )
        conn.execute(
            "CREATE UNIQUE INDEX shared_identity_new_encode ON shared_identity_new(provider,external_id)"
        )
        conn.execute(f"""INSERT INTO shared_identity_new(provider,external_id)
            SELECT d.provider,d.external_id FROM {DICTIONARY} d
            WHERE NOT EXISTS(SELECT 1 FROM nodes n WHERE n.provider=d.provider AND n.external_id=d.external_id)
            ORDER BY d.id""")
        conn.execute(
            "CREATE TEMP TABLE identity_map(old_id INTEGER PRIMARY KEY,new_id INTEGER NOT NULL UNIQUE)"
        )
        conn.execute(f"""INSERT INTO identity_map
            SELECT d.id,n.id FROM {DICTIONARY} d JOIN shared_identity_new n USING(provider,external_id)""")
        _assert_same(
            conn,
            f"SELECT id,provider,external_id FROM {DICTIONARY}",
            "SELECT m.old_id,n.provider,n.external_id FROM identity_map m JOIN shared_identity_new n ON n.id=m.new_id",
            DICTIONARY,
        )
        conn.execute(
            f"CREATE TABLE {MEMBERS}(id INTEGER PRIMARY KEY REFERENCES {DICTIONARY}(id))"
        )
        conn.execute(f"INSERT INTO {MEMBERS} SELECT id FROM nodes")
        _assert_same(
            conn,
            "SELECT id,provider,external_id FROM nodes",
            f"SELECT d.id,d.provider,d.external_id FROM shared_identity_new d JOIN {MEMBERS} g ON g.id=d.id",
            "nodes",
        )
        # Use FK metadata rather than guessing which integer columns hold IDs.
        tables = conn.execute(
            "SELECT name,sql FROM main.sqlite_master WHERE type='table' AND sql IS NOT NULL ORDER BY name"
        ).fetchall()
        for table, ddl in tables:
            if table in {MEMBERS, "nodes", DICTIONARY, "shared_identity_new"}:
                continue
            foreign = conn.execute(
                f"PRAGMA main.foreign_key_list({_q(table)})"
            ).fetchall()
            mapped = [r[3] for r in foreign if r[2] == DICTIONARY]
            graph = any(r[2] == "nodes" for r in foreign)
            if not mapped and not graph:
                continue
            columns = [
                r[1] for r in conn.execute(f"PRAGMA main.table_info({_q(table)})")
            ]
            joins = " ".join(
                f"JOIN identity_map m{i} ON m{i}.old_id=x.{_q(col)}"
                for i, col in enumerate(mapped)
            )
            projection = ",".join(
                f"m{mapped.index(col)}.new_id" if col in mapped else f"x.{_q(col)}"
                for col in columns
            )
            if graph:
                ddl = graph_fk_ddl(ddl, MEMBERS)
            _rebuild(conn, table, ddl, projection, joins)
        conn.execute("DROP TABLE nodes")
        conn.execute(f"DROP TABLE {DICTIONARY}")
        conn.execute(f"ALTER TABLE shared_identity_new RENAME TO {DICTIONARY}")
        conn.execute("DROP INDEX shared_identity_new_encode")
        conn.execute(
            f"CREATE UNIQUE INDEX {DICTIONARY}_encode ON {DICTIONARY}(provider,external_id)"
        )
        conn.execute(
            f"CREATE VIEW nodes AS SELECT d.id,d.provider,d.external_id FROM {DICTIONARY} d JOIN {MEMBERS} g ON g.id=d.id"
        )
        conn.execute("DROP TABLE temp.identity_map")
        errors = conn.execute("PRAGMA main.foreign_key_check").fetchmany(5)
        if errors:
            raise RuntimeError(f"Identity migration foreign keys failed: {errors}")
    except BaseException:
        conn.execute("ROLLBACK TO compact_identities")
        raise
    finally:
        conn.execute("RELEASE compact_identities")
        conn.execute(f"PRAGMA legacy_alter_table={legacy}")
