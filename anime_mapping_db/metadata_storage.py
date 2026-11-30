"""Lossless dictionary encoding of high-volume catalogue metadata in release DBs."""

from __future__ import annotations

import sqlite3


# Column groups are independent dictionaries. Never identify a title by its name.
# Each public view has the original column order, values and provenance.
_LAYOUTS = {
    "title_names": (
        ("identity", ("provider", "external_id")),
        ("language", ("language",)),
        ("text", ("name", "normalized_name")),
        ("claim", ("kind", "dataset", "source_field")),
    ),
    "title_catalogue_ids": (
        ("identity", ("provider", "external_id")),
        ("dataset", ("dataset",)),
    ),
    "title_catalogue_references": (
        ("identity", ("provider", "external_id")),
        ("target_identity", ("target_provider", "target_id")),
        ("scope", ("relation_scope",)),
        ("dataset", ("dataset",)),
    ),
    "source_references": (
        ("identity", ("source_provider", "source_id")),
        ("target_identity", ("target_provider", "target_id")),
        ("scope", ("relation_scope",)),
    ),
    "identifier_aliases": (
        ("identity", ("namespace", "external_id")),
        ("target_identity", ("canonical_provider", "canonical_id")),
        ("status", ("status",)),
        ("dataset", ("dataset",)),
    ),
    "identifier_labels": (
        ("identity", ("namespace", "external_id")),
        ("label", ("label",)),
        ("dataset", ("dataset",)),
    ),
}
_DICT_COLUMNS = {
    "identity": ("provider", "external_id"),
    "language": ("tag",),
    "text": ("name", "normalized_name"),
    "dataset": ("name",),
    "claim": ("kind", "dataset", "source_field"),
    "scope": ("value",),
    "status": ("value",),
    "label": ("value",),
}


def _dictionary(role: str) -> str:
    return "metadata_" + role.removeprefix("target_") + "_dictionary"


def compact_metadata(conn: sqlite3.Connection) -> None:
    """Replace repeated strings with integer IDs; preserve exact logical rows.

    Called only on release copies, not writable staging databases. A failed
    comparison aborts packaging rather than silently discarding information.
    """
    layouts = {
        table: layout
        for table, layout in _LAYOUTS.items()
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type='table'", (table,)
        ).fetchone()
    }
    if not layouts:
        return
    for role, columns in _DICT_COLUMNS.items():
        selections = [
            f"SELECT DISTINCT {','.join(source)} FROM {table}"
            for table, layout in layouts.items()
            for name, source in layout
            if name.removeprefix("target_") == role
        ]
        if not selections:
            continue
        dictionary = _dictionary(role)
        definition = ",".join(f"{column} TEXT NOT NULL" for column in columns)
        packed = ",".join(columns)
        conn.execute(f"CREATE TABLE {dictionary}(id INTEGER PRIMARY KEY,{definition})")
        conn.execute(
            f"CREATE UNIQUE INDEX {dictionary}_encode ON {dictionary}({packed})"
        )
        conn.execute(
            f"INSERT INTO {dictionary}({packed}) "
            + " UNION ".join(selections)
            + f" ORDER BY {','.join(str(i + 1) for i in range(len(columns)))}"
        )

    for table, layout in layouts.items():
        stored = table + "_packed"
        roles = [role for role, _ in layout]
        keys = ",".join(role + "_id" for role in roles)
        definitions = ",".join(
            f"{role}_id INTEGER NOT NULL REFERENCES {_dictionary(role)}(id)"
            for role in roles
        )
        conn.execute(
            f"CREATE TABLE {stored}({definitions},PRIMARY KEY({keys})) WITHOUT ROWID"
        )
        encode = []
        decode = []
        projection = {}
        original_columns = [
            row[1] for row in conn.execute(f"PRAGMA table_info({table})")
        ]
        refs = []
        for role, source in layout:
            columns = _DICT_COLUMNS[role.removeprefix("target_")]
            alias = role + "_d"
            dictionary = _dictionary(role)
            condition = " AND ".join(
                f"{alias}.{column}=original.{field}"
                for column, field in zip(columns, source, strict=True)
            )
            encode.append(f"JOIN {dictionary} {alias} ON {condition}")
            decode.append(f"JOIN {dictionary} {alias} ON {alias}.id=packed.{role}_id")
            projection.update(
                {
                    field: f"{alias}.{column} AS {field}"
                    for column, field in zip(columns, source, strict=True)
                }
            )
            refs.append(f"{alias}.id")
        # A plain INSERT deliberately fails on any unexpected collision.
        conn.execute(
            f"INSERT INTO {stored} SELECT {','.join(refs)} FROM {table} original "
            + " ".join(encode)
        )
        if "target_identity" in roles:
            conn.execute(
                f"CREATE INDEX {stored}_reverse ON {stored}(target_identity_id)"
            )
        if table == "title_names":
            conn.execute(f"CREATE INDEX {stored}_search ON {stored}(text_id)")
            conn.execute(
                "CREATE INDEX metadata_text_search "
                "ON metadata_text_dictionary(normalized_name)"
            )
        # Dataset-only scans are used by incremental rebuilds and statistics, not
        # hot lookups. An extra B-tree here would copy the entire packed PK.
        ordered = ",".join(projection[column] for column in original_columns)
        decoded = f"SELECT {ordered} FROM {stored} packed " + " ".join(decode)
        original_count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        packed_count = conn.execute(f"SELECT COUNT(*) FROM {stored}").fetchone()[0]
        if original_count != packed_count:
            raise RuntimeError(f"Metadata row count changed: {table}")
        if conn.execute(f"SELECT * FROM {table} EXCEPT {decoded} LIMIT 1").fetchone():
            raise RuntimeError(f"Metadata content changed: {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"CREATE VIEW {table} AS {decoded}")

    # Original text is not a lookup key in the read-only database. Keep only
    # the smaller normalized-name search index after exact conversion.
    if "title_names" in layouts:
        conn.execute("DROP INDEX metadata_text_dictionary_encode")
