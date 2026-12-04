"""Lossless dictionary encoding of high-volume catalogue metadata in release DBs."""

from __future__ import annotations

import sqlite3


# Column groups are independent dictionaries. Never identify a title by its name.
# Each public view has the original column order, values and provenance.
_LAYOUTS = {
    "work_entity_names": (
        ("identity", ("provider", "external_id")),
        ("work_name", ("language", "kind", "name", "normalized_name", "source_field")),
        ("dataset", ("dataset",)),
    ),
    "work_relation_claims": (
        ("identity", ("provider", "external_id")),
        ("target_identity", ("target_provider", "target_id")),
        ("work_relation", ("relation", "position", "source_field")),
        ("dataset", ("dataset",)),
    ),
    "work_resource_claims": (
        ("identity", ("provider", "external_id")),
        ("work_url", ("url",)),
        ("work_resource", ("link_type", "language", "source_field")),
        ("dataset", ("dataset",)),
    ),
    "work_match_facts": (
        ("identity", ("provider", "external_id")),
        ("work_fact", ("year", "format", "episodes")),
        ("dataset", ("dataset",)),
    ),
    "title_url_parts": (
        ("identity", ("provider", "external_id")),
        ("url_origin", ("provider", "scheme", "host")),
        ("url_path", ("prefix", "suffix", "embedded")),
        ("url_provenance", ("dataset", "source_field", "basis")),
    ),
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
    "work_name": ("language", "kind", "name", "normalized_name", "source_field"),
    "work_relation": ("relation", "position", "source_field"),
    "work_url": ("url",),
    "work_resource": ("link_type", "language", "source_field"),
    "work_fact": ("year", "format", "episodes"),
    "url_origin": ("provider", "scheme", "host"),
    "url_path": ("prefix", "suffix", "embedded"),
    "url_provenance": ("dataset", "source_field", "basis"),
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
        if table == "title_url_parts":
            conn.execute(
                "CREATE INDEX metadata_url_origin_lookup ON metadata_url_origin_dictionary(scheme,host)"
            )
            conn.execute(
                f"CREATE INDEX {stored}_reverse ON {stored}(url_origin_id,url_path_id)"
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


def compact_catalogue_memberships(conn: sqlite3.Connection) -> None:
    """Share identical source-dataset sets; preserve every catalogue claim."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_catalogue_ids_packed' AND type='table'"
    ).fetchone():
        return
    # Sorted integer sequences are canonical, independent of insertion order.
    conn.execute(
        "CREATE TEMP TABLE catalogue_grouped AS "
        "SELECT identity_id,group_concat(dataset_id) AS signature FROM "
        "(SELECT identity_id,dataset_id FROM title_catalogue_ids_packed "
        "ORDER BY identity_id,dataset_id) GROUP BY identity_id"
    )
    conn.execute(
        "CREATE TABLE metadata_catalogue_sets("
        "id INTEGER PRIMARY KEY,signature TEXT NOT NULL UNIQUE)"
    )
    conn.execute(
        "INSERT INTO metadata_catalogue_sets(signature) "
        "SELECT DISTINCT signature FROM catalogue_grouped ORDER BY signature"
    )
    conn.execute(
        "CREATE TABLE metadata_catalogue_members("
        "set_id INTEGER NOT NULL REFERENCES metadata_catalogue_sets(id),"
        "dataset_id INTEGER NOT NULL REFERENCES metadata_dataset_dictionary(id),"
        "PRIMARY KEY(set_id,dataset_id)) WITHOUT ROWID"
    )
    conn.executemany(
        "INSERT INTO metadata_catalogue_members VALUES (?,?)",
        (
            (set_id, int(dataset))
            for set_id, signature in conn.execute(
                "SELECT id,signature FROM metadata_catalogue_sets"
            )
            for dataset in signature.split(",")
        ),
    )
    conn.execute(
        "CREATE TABLE metadata_catalogue_identity_sets("
        "identity_id INTEGER PRIMARY KEY REFERENCES metadata_identity_dictionary(id),"
        "set_id INTEGER NOT NULL REFERENCES metadata_catalogue_sets(id))"
    )
    conn.execute(
        "INSERT INTO metadata_catalogue_identity_sets "
        "SELECT g.identity_id,s.id FROM catalogue_grouped g "
        "JOIN metadata_catalogue_sets s ON s.signature=g.signature"
    )
    decoded = (
        "SELECT p.identity_id,m.dataset_id FROM metadata_catalogue_identity_sets p "
        "JOIN metadata_catalogue_members m ON m.set_id=p.set_id"
    )
    original = "SELECT identity_id,dataset_id FROM title_catalogue_ids_packed"
    if (
        conn.execute(f"SELECT COUNT(*) FROM ({original})").fetchone()
        != conn.execute(f"SELECT COUNT(*) FROM ({decoded})").fetchone()
        or conn.execute(f"{original} EXCEPT {decoded} LIMIT 1").fetchone()
    ):
        raise RuntimeError("Catalogue membership changed during compaction")
    conn.execute("DROP VIEW title_catalogue_ids")
    conn.execute("DROP TABLE title_catalogue_ids_packed")
    conn.execute(
        "CREATE VIEW title_catalogue_ids AS "
        "SELECT i.provider,i.external_id,d.name AS dataset "
        "FROM metadata_catalogue_identity_sets p "
        "JOIN metadata_identity_dictionary i ON i.id=p.identity_id "
        "JOIN metadata_catalogue_members m ON m.set_id=p.set_id "
        "JOIN metadata_dataset_dictionary d ON d.id=m.dataset_id"
    )
    conn.execute("DROP TABLE catalogue_grouped")


def compact_name_claims(conn: sqlite3.Connection) -> None:
    """Dictionary encode identical provenance sets per identity/language/text."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_names_packed' AND type='table'"
    ).fetchone():
        return
    conn.execute("SAVEPOINT compact_name_claims")
    try:
        conn.execute(
            "CREATE TEMP TABLE name_groups AS SELECT identity_id,language_id,text_id,"
            "group_concat(claim_id) AS signature FROM "
            "(SELECT identity_id,language_id,text_id,claim_id FROM title_names_packed "
            "ORDER BY identity_id,language_id,text_id,claim_id) "
            "GROUP BY identity_id,language_id,text_id"
        )
        conn.execute(
            "CREATE TABLE name_claim_sets(id INTEGER PRIMARY KEY,signature TEXT NOT NULL UNIQUE)"
        )
        conn.execute(
            "INSERT INTO name_claim_sets(signature) SELECT DISTINCT signature FROM name_groups ORDER BY signature"
        )
        conn.execute("""CREATE TABLE name_claim_members(
            set_id INTEGER NOT NULL REFERENCES name_claim_sets(id),
            claim_id INTEGER NOT NULL REFERENCES metadata_claim_dictionary(id),
            PRIMARY KEY(set_id,claim_id)) WITHOUT ROWID""")
        conn.executemany(
            "INSERT INTO name_claim_members VALUES(?,?)",
            (
                (set_id, int(value))
                for set_id, signature in conn.execute(
                    "SELECT id,signature FROM name_claim_sets"
                )
                for value in signature.split(",")
            ),
        )
        conn.execute("""CREATE TABLE title_names_grouped(
            identity_id INTEGER NOT NULL REFERENCES metadata_identity_dictionary(id),
            language_id INTEGER NOT NULL REFERENCES metadata_language_dictionary(id),
            text_id INTEGER NOT NULL REFERENCES metadata_text_dictionary(id),
            set_id INTEGER NOT NULL REFERENCES name_claim_sets(id),
            PRIMARY KEY(identity_id,language_id,text_id)) WITHOUT ROWID""")
        conn.execute(
            "INSERT INTO title_names_grouped SELECT g.identity_id,g.language_id,g.text_id,s.id FROM name_groups g JOIN name_claim_sets s USING(signature)"
        )
        conn.execute(
            "CREATE INDEX title_names_grouped_search ON title_names_grouped(text_id)"
        )
        decoded = "SELECT g.identity_id,g.language_id,g.text_id,m.claim_id FROM title_names_grouped g JOIN name_claim_members m USING(set_id)"
        original = (
            "SELECT identity_id,language_id,text_id,claim_id FROM title_names_packed"
        )
        if (
            conn.execute(f"SELECT COUNT(*) FROM ({original})").fetchone()
            != conn.execute(f"SELECT COUNT(*) FROM ({decoded})").fetchone()
        ):
            raise RuntimeError("Name provenance count changed")
        for a, b in ((original, decoded), (decoded, original)):
            if conn.execute(f"{a} EXCEPT {b} LIMIT 1").fetchone():
                raise RuntimeError("Name provenance content changed")
        conn.execute("DROP TABLE title_names_packed")
        conn.execute("CREATE VIEW title_names_packed AS " + decoded)
        conn.execute("DROP TABLE name_groups")
    except BaseException:
        conn.execute("ROLLBACK TO compact_name_claims")
        raise
    finally:
        conn.execute("RELEASE compact_name_claims")
