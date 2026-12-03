"""Lossless template encoding of source record keys in published evidence."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter

RECORD_STORAGE = "decimal-template-v1"
_DECIMAL = re.compile(r"[0-9]+")
_LITERAL = ("", "", "")
_MIN_REPETITIONS = 32


def _candidate(key: str):
    matches = list(_DECIMAL.finditer(key))
    if not 1 <= len(matches) <= 2:
        return None
    chunks, values = [], []
    pos = 0
    for match in matches:
        chunks.append(key[pos : match.start()])
        value = match.group()
        if len(value) > 19:
            return None
        number = int(value)
        values.append(number if number <= 2**63 - 1 and str(number) == value else value)
        pos = match.end()
    chunks.append(key[pos:])
    if len(matches) == 1:
        chunks.append("")
        values.append(None)
    return tuple(chunks), tuple(values)


def create_packed_records(conn: sqlite3.Connection) -> None:
    """Copy original.records into an indexed lossless SQL projection.

    Use a literal fallback for arbitrary keys; no record identity is inferred
    from a template or normalized. Record IDs and all FK targets are unchanged.
    """
    counts = Counter()
    for (key,) in conn.execute("SELECT record_key FROM original.records"):
        candidate = _candidate(key)
        if candidate:
            counts[candidate[0]] += 1
    templates = {_LITERAL: 1}
    for template, count in sorted(counts.items()):
        if (
            template not in templates
            and count >= _MIN_REPETITIONS
            and sum(len(part.encode("utf-8")) for part in template) >= 4
        ):
            templates[template] = len(templates) + 1
    conn.execute("""CREATE TABLE record_key_templates(
        id INTEGER PRIMARY KEY,prefix TEXT NOT NULL,middle TEXT NOT NULL,suffix TEXT NOT NULL)""")
    conn.executemany(
        "INSERT INTO record_key_templates VALUES(?,?,?,?)",
        ((i, *template) for template, i in templates.items()),
    )
    conn.execute("""CREATE TABLE records_packed(
        id INTEGER PRIMARY KEY,
        dataset_id INTEGER NOT NULL REFERENCES datasets(id),
        template_id INTEGER NOT NULL REFERENCES record_key_templates(id),
        key_a BLOB NOT NULL CHECK(typeof(key_a) IN ('integer','text')),
        key_b BLOB CHECK(typeof(key_b) IN ('integer','text','null')),
        evidence_group_id INTEGER NOT NULL REFERENCES evidence_groups(id),
        weight INTEGER NOT NULL)""")

    def encoded():
        for i, d, key, g, w in conn.execute(
            "SELECT id,dataset_id,record_key,evidence_group_id,weight FROM original.records ORDER BY id"
        ):
            candidate = _candidate(key)
            if candidate and candidate[0] in templates:
                template, values = candidate
                yield i, d, templates[template], *values, g, w
            else:
                yield i, d, 1, key, None, g, w

    conn.executemany("INSERT INTO records_packed VALUES(?,?,?,?,?,?,?)", encoded())
    conn.execute("CREATE INDEX records_dataset_idx ON records_packed(dataset_id)")
    conn.execute("""CREATE VIEW records AS
        SELECT r.id,r.dataset_id,
        t.prefix||CAST(r.key_a AS TEXT)||t.middle||COALESCE(CAST(r.key_b AS TEXT),'')||t.suffix AS record_key,
        r.evidence_group_id,r.weight
        FROM records_packed r JOIN record_key_templates t ON t.id=r.template_id""")
    if (
        conn.execute("SELECT COUNT(*) FROM records").fetchone()
        != conn.execute("SELECT COUNT(*) FROM original.records").fetchone()
    ):
        raise RuntimeError("Record count changed during template encoding")
    for a, b in (("main", "original"), ("original", "main")):
        if conn.execute(
            f"SELECT * FROM {a}.records EXCEPT SELECT * FROM {b}.records LIMIT 1"
        ).fetchone():
            raise RuntimeError("Record contents changed during template encoding")
