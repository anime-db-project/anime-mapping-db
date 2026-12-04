"""Conservative cross-source franchise groups with deterministic native seeds.

A franchise group is independent of the title equivalence graph. Every source
franchise receives a stable seed identifier. A group can use an older seed
after a new source joins; other native seeds remain resolvable aliases.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

TABLE = "franchise_group_assignments"


def seed_id(native_key: str) -> str:
    return "amfr:" + hashlib.sha256(native_key.encode("utf-8")).hexdigest()[:32]


def materialize_franchise_groups(
    conn: sqlite3.Connection, previous_db: Path | None = None
):
    """Match only same observed membership (>=2 mapped titles) and a shared
    normalized explicit franchise name, with one native franchise per source.
    Missing/ambiguous members, competing source franchises and missing names
    leave each source franchise independent. Never infer title equality.
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='franchise_members'"
    ).fetchone():
        return {"groups": 0, "cross_source": 0}
    prior = {}
    if previous_db is not None and Path(previous_db).is_file():
        with closing(
            sqlite3.connect(Path(previous_db).resolve().as_uri() + "?mode=ro", uri=True)
        ) as old:
            if old.execute(
                "SELECT 1 FROM sqlite_master WHERE name=?", (TABLE,)
            ).fetchone():
                prior = dict(old.execute(f"SELECT franchise_key,group_id FROM {TABLE}"))
    # Anchor IDs of singleton graph components aren't proof of title equivalence.
    confirmed = {
        row[0]
        for row in conn.execute(
            """SELECT e.anchor_id FROM entities e JOIN entity_nodes n USING(entity_id)
        GROUP BY e.anchor_id HAVING COUNT(*)>=2"""
        )
    }
    members = defaultdict(set)
    sources = dict(conn.execute("SELECT franchise_key,provider FROM franchises"))
    for key, source, p, v, anchor in conn.execute(
        "SELECT franchise_key,franchise_provider,provider,external_id,anchor_id FROM franchise_members"
    ):
        sources[key] = source
        members[key].add((p, v, anchor))
    # A conflict on the source title itself is a veto, even if a component exists.
    conflicted = set(
        conn.execute("""SELECT DISTINCT n.provider,n.external_id
        FROM conflicts c JOIN nodes n ON n.id=c.source_node""")
    )
    names = defaultdict(set)
    for p, v, n in conn.execute(
        """SELECT provider,external_id,normalized_name FROM work_entity_names
        WHERE length(normalized_name)>=2 AND provider IN (SELECT DISTINCT provider FROM franchises)"""
    ):
        key = f"franchise:{p}:{v}"
        if key in sources:
            names[key].add(n)
    by_signature = defaultdict(list)
    standalone = set(sources)
    for key, rows in members.items():
        anchors = {anchor for _, _, anchor in rows}
        if (
            len(anchors) < 2
            or len(anchors) != len(rows)
            or not anchors <= confirmed
            or any((p, v) in conflicted for p, v, _ in rows)
        ):
            continue
        by_signature[tuple(sorted(anchors))].append(key)
    clusters = []
    for keys in by_signature.values():
        if len(keys) < 2 or len({sources[k] for k in keys}) != len(keys):
            continue
        if not set.intersection(*(names[k] for k in keys)):
            continue
        keys = sorted(keys)
        clusters.append(keys)
        standalone.difference_update(keys)
    clusters.extend([key] for key in sorted(standalone))
    conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
    conn.execute(f"""CREATE TABLE {TABLE}(
        franchise_key TEXT PRIMARY KEY,
        native_group_id TEXT NOT NULL UNIQUE,
        group_id TEXT NOT NULL,
        basis TEXT NOT NULL CHECK(basis IN ('native','exact_members_and_name'))
        ) WITHOUT ROWID""")
    conn.execute(f"CREATE INDEX franchise_group_members_idx ON {TABLE}(group_id)")
    for keys in sorted(clusters):
        seeds = {seed_id(key) for key in keys}
        # Only reuse a previous group's ID when its native seed is still in
        # this group. A split can never cause one ID to identify two groups.
        reusable = {prior[key] for key in keys if key in prior and prior[key] in seeds}
        chosen = min(reusable) if reusable else seed_id(keys[0])
        basis = "exact_members_and_name" if len(keys) > 1 else "native"
        conn.executemany(
            f"INSERT INTO {TABLE} VALUES(?,?,?,?)",
            ((key, seed_id(key), chosen, basis) for key in keys),
        )
    return {"groups": len(clusters), "cross_source": sum(len(c) > 1 for c in clusters)}


def create_franchise_group_views(conn):
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name=?", (TABLE,)
    ).fetchone():
        return
    conn.executescript("""
        CREATE VIEW IF NOT EXISTS franchise_groups AS
            SELECT group_id,COUNT(*) AS source_franchises,MIN(basis) AS basis
            FROM franchise_group_assignments GROUP BY group_id;
        CREATE VIEW IF NOT EXISTS franchise_group_members AS
            SELECT DISTINCT g.group_id,m.provider,m.external_id,m.anchor_id,
                m.franchise_key,m.dataset
            FROM franchise_group_assignments g JOIN franchise_members m USING(franchise_key);
    """)
