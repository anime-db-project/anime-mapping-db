"""Release evidence stores observations, not a second copy of the runtime.

SQLite persistent views cannot reference attached databases. The public audit
connection creates TEMP views after validating the exact paired runtime.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from anime_mapping_db.storage.evidence_membership import (
    MEMBERSHIP_STORAGE,
    pack_membership,
    packed_edge_sql,
)
from anime_mapping_db.storage.evidence_records import (
    RECORD_STORAGE,
    create_packed_records,
)

from anime_mapping_db.storage.provenance import ONLY_DDL, observation_view

EVIDENCE_LAYOUT = "paired-runtime-v1"
SHARED_OBJECTS = (
    "title_names",
    "title_url_parts",
    "title_catalogue_ids",
    "title_catalogue_references",
    "identifier_namespaces",
    "identifier_aliases",
    "identifier_labels",
    "source_references",
    "kodik_material_ids",
    "kodik_translation_types",
    "manual_url_domains",
    "manual_provider_origins",
    "manual_title_templates",
    "source_link_urls",
    "source_link_claims",
    "work_relation_claims",
    "work_formats",
    "work_resource_claims",
    "work_entity_names",
    "franchise_group_assignments",
)
PAIR_TABLES = ("metadata", "datasets", "evidence_groups", "records", "record_nodes")
SHARED_VIEWS = (
    "title_name_language_claims",
    "title_languages",
    "title_source_languages",
    "title_urls",
    "source_urls",
    "url_templates",
    "source_url_catalogue",
    "url_template_catalogue",
    "source_links",
    "source_link_evidence",
    "franchises",
    "franchise_members",
    "franchise_groups",
    "franchise_group_members",
    "work_relation_anchors",
    "unmatched_catalogue",
    "manual_source_urls",
    "manual_url_templates",
    "kodik_materials",
    "kodik_translations",
    "source_registry",
    "identifier_provenance",
    "source_namespaces",
    "source_identifier_types",
    "typed_identifier_aliases",
    "typed_identifier_labels",
    "typed_source_references",
    "typed_identifier_registry",
)
# These are lossless implementations of the shared logical objects above, not
# additional source observations. Fail closed if a future builder adds another
# evidence-only table without an explicit distribution policy.
LEGACY_PHYSICAL = {
    # Old releases included build-only descriptive facts. They are
    # intentionally omitted from the new public evidence/runtime pair.
    "work_match_facts",
    "work_match_facts_packed",
    "metadata_work_fact_dictionary",
    "nodes",
    "edge_evidence",
    "source_namespaces",
    "source_identifier_keys",
    "metadata_catalogue_identity_sets",
    "metadata_catalogue_members",
    "metadata_catalogue_sets",
    "name_claim_members",
    "name_claim_sets",
    "title_names_grouped",
    "title_url_literal_lookup",
    *(name + "_packed" for name in SHARED_OBJECTS),
    *(
        "metadata_" + role + "_dictionary"
        for role in (
            "identity",
            "language",
            "text",
            "claim",
            "dataset",
            "scope",
            "status",
            "label",
            "url_origin",
            "url_path",
            "url_provenance",
            "work_relation",
            "work_format",
            "work_url",
            "work_resource",
            "work_name",
        )
    ),
}


def file_sha256(path: Path) -> str:
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def node_sha256(conn: sqlite3.Connection, schema: str) -> str:
    digest = hashlib.sha256()
    for row in conn.execute(
        f"SELECT id,provider,external_id FROM {schema}.nodes ORDER BY id"
    ):
        digest.update(
            json.dumps(tuple(row), ensure_ascii=False, separators=(",", ":")).encode()
        )
        digest.update(b"\n")
    return digest.hexdigest()


def _has(conn, schema, name):
    return (
        conn.execute(
            f"SELECT 1 FROM {schema}.sqlite_master WHERE name=? AND type IN ('table','view')",
            (name,),
        ).fetchone()
        is not None
    )


def metadata(conn, schema):
    return (
        dict(conn.execute(f"SELECT key,value FROM {schema}.metadata"))
        if _has(conn, schema, "metadata")
        else {}
    )


def is_paired(conn, schema="main"):
    return metadata(conn, schema).get("evidence_layout") == EVIDENCE_LAYOUT


def _equal(conn, left, right, name):
    for a, b in ((left, right), (right, left)):
        if conn.execute(
            f'SELECT * FROM {a}."{name}" EXCEPT SELECT * FROM {b}."{name}" LIMIT 1'
        ).fetchone():
            raise RuntimeError(f"Evidence/runtime mismatch in {name}")


def _check_generation(evidence, runtime):
    if runtime.get("database_role") != "runtime":
        raise RuntimeError("Evidence requires a runtime mapping database")
    for key in (
        "build_id",
        "built_at",
        "datasets",
        "records",
        "evidence",
        "edges",
        "accepted_edges",
        "conflicts",
    ):
        if evidence.get(key) != runtime.get(key):
            raise RuntimeError(f"Evidence/runtime generations differ: {key}")


def validate_attached_pair(conn, evidence_schema, runtime_schema, *, verify_nodes=True):
    ev = metadata(conn, evidence_schema)
    rt = metadata(conn, runtime_schema)
    _check_generation(ev, rt)
    if not ev.get("runtime_node_sha256"):
        raise RuntimeError("Paired evidence has no runtime node checksum")
    if verify_nodes and node_sha256(conn, runtime_schema) != ev["runtime_node_sha256"]:
        raise RuntimeError("Evidence/runtime node identifiers differ")


def edge_sql(
    evidence_schema: str,
    runtime_schema: str,
    *,
    nodes_relation: str | None = None,
    members_relation: str | None = None,
    packed: bool = False,
) -> str:
    nodes_relation = nodes_relation or f"{runtime_schema}.nodes"
    if packed:
        return packed_edge_sql(evidence_schema, nodes_relation)
    members_relation = members_relation or f"{evidence_schema}.record_nodes"
    return f"""SELECT l.record_id,l.node_id AS a_node,r.node_id AS b_node
        FROM {members_relation} l
        JOIN {members_relation} r
          ON r.record_id=l.record_id AND r.node_id>l.node_id
        JOIN {nodes_relation} a ON a.id=l.node_id
        JOIN {nodes_relation} b ON b.id=r.node_id
        WHERE a.provider<>b.provider"""


@contextmanager
def open_evidence(
    evidence_path: Path, runtime_path: Path | None = None, *, verify_asset=True
):
    """Read legacy evidence or a validated pair with the original logical names.

    Runtime is attached read-only. The default verifies the published runtime
    asset hash; verify_asset=False is for local override edits, and still checks
    generation and exact node numbering. No temp views are persisted.
    """
    evidence_path = Path(evidence_path)
    with closing(
        sqlite3.connect(evidence_path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        if is_paired(conn):
            runtime_path = (
                Path(runtime_path)
                if runtime_path is not None
                else evidence_path.with_name("mappings.db")
            )
            if not runtime_path.is_file():
                raise RuntimeError("Paired evidence requires the matching mappings.db")
            conn.execute(
                "ATTACH DATABASE ? AS runtime",
                (runtime_path.resolve().as_uri() + "?mode=ro",),
            )
            validate_attached_pair(conn, "main", "runtime")
            ev = metadata(conn, "main")
            if verify_asset and file_sha256(runtime_path) != ev.get(
                "paired_runtime_sha256"
            ):
                raise RuntimeError("Evidence/runtime asset checksum differs")
            conn.execute(
                "CREATE TEMP VIEW nodes AS SELECT id,provider,external_id FROM runtime.nodes"
            )
            conn.execute(
                "CREATE TEMP VIEW edge_evidence AS "
                + edge_sql(
                    "main", "runtime", packed=_has(conn, "main", "record_node_pairs")
                )
            )
            for name in (*SHARED_OBJECTS, *SHARED_VIEWS):
                if _has(conn, "runtime", name):
                    conn.execute(
                        f'CREATE TEMP VIEW "{name}" AS SELECT * FROM runtime."{name}"'
                    )
            if conn.execute(
                "SELECT 1 FROM main.record_nodes m LEFT JOIN runtime.nodes n ON n.id=m.node_id WHERE n.id IS NULL LIMIT 1"
            ).fetchone():
                raise RuntimeError("Evidence contains a missing runtime node")
            if (
                _has(conn, "main", "identifier_only_observations")
                and conn.execute(
                    "SELECT 1 FROM main.identifier_only_observations o LEFT JOIN runtime.nodes n ON n.id=o.node_id WHERE n.id IS NULL LIMIT 1"
                ).fetchone()
            ):
                raise RuntimeError(
                    "Identifier-only observation references missing runtime node"
                )
        observation_view(conn)
        conn.execute("PRAGMA query_only=ON")
        yield conn


def create_paired_evidence(source: Path, runtime: Path, destination: Path) -> None:
    """Validate all omitted logical data, then write only source provenance."""
    source, runtime, destination = map(Path, (source, runtime, destination))
    if not source.is_file() or not runtime.is_file() or destination.exists():
        raise ValueError(
            "Paired evidence requires two existing inputs and a new output"
        )
    if destination.resolve() in {source.resolve(), runtime.resolve()}:
        raise ValueError("Cannot replace either input")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(destination.resolve().as_uri(), uri=True)) as conn:
            conn.execute("PRAGMA temp_store=FILE")
            conn.execute("PRAGMA foreign_keys=ON")
            for name, path in (("original", source), ("runtime", runtime)):
                conn.execute(
                    f"ATTACH DATABASE ? AS {name}",
                    (path.resolve().as_uri() + "?mode=ro",),
                )
            physical = {
                name
                for (name,) in conn.execute(
                    "SELECT name FROM original.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            unknown = (
                physical
                - set(PAIR_TABLES)
                - set(SHARED_OBJECTS)
                - LEGACY_PHYSICAL
                - {"identifier_only_observations"}
                - (
                    {
                        "records_packed",
                        "record_key_templates",
                        "record_node_pairs",
                        "record_node_tail",
                    }
                    if is_paired(conn, "original")
                    else set()
                )
            )
            if unknown:
                raise RuntimeError(
                    f"No paired evidence storage policy for {sorted(unknown)}"
                )
            ev, rt = metadata(conn, "original"), metadata(conn, "runtime")
            _check_generation(ev, rt)
            if is_paired(conn, "original"):
                validate_attached_pair(conn, "original", "runtime")
                original_edges = edge_sql(
                    "original",
                    "runtime",
                    packed=_has(conn, "original", "record_node_pairs"),
                )
            else:
                _equal(conn, "original", "runtime", "nodes")
                original_edges = (
                    "SELECT record_id,a_node,b_node FROM original.edge_evidence"
                )
                for name in SHARED_OBJECTS:
                    if not _has(conn, "original", name):
                        continue
                    if _has(conn, "runtime", name):
                        _equal(conn, "original", "runtime", name)
                    elif conn.execute(
                        f'SELECT 1 FROM original."{name}" LIMIT 1'
                    ).fetchone():
                        raise RuntimeError(
                            f"Evidence-only metadata would be lost: {name}"
                        )
            # Explicit table definitions keep evidence independent of physical runtime layout.
            conn.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE datasets(
                    id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,
                    source_url TEXT NOT NULL,importer TEXT NOT NULL,license_note TEXT NOT NULL,
                    sha256 TEXT NOT NULL,downloaded_at TEXT NOT NULL,record_count INTEGER NOT NULL);
                CREATE TABLE evidence_groups(id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE);
            """)
            for name in PAIR_TABLES[:3]:
                conn.execute(
                    f'INSERT INTO main."{name}" SELECT * FROM original."{name}"'
                )
                _equal(conn, "main", "original", name)
            if _has(conn, "original", "identifier_only_observations"):
                conn.execute(ONLY_DDL)
                conn.execute(
                    "INSERT INTO main.identifier_only_observations SELECT * FROM original.identifier_only_observations"
                )
                _equal(conn, "main", "original", "identifier_only_observations")
                if conn.execute(
                    "SELECT 1 FROM main.identifier_only_observations o LEFT JOIN runtime.nodes n ON n.id=o.node_id WHERE n.id IS NULL LIMIT 1"
                ).fetchone():
                    raise RuntimeError(
                        "Identifier-only observation references missing runtime node"
                    )
            create_packed_records(conn)
            conn.execute("""CREATE TABLE record_nodes(
                record_id INTEGER NOT NULL REFERENCES records_packed(id),
                node_id INTEGER NOT NULL,
                PRIMARY KEY(record_id,node_id)) WITHOUT ROWID""")
            if _has(conn, "original", "record_nodes"):
                conn.execute(
                    "INSERT INTO main.record_nodes SELECT * FROM original.record_nodes"
                )
                _equal(conn, "main", "original", "record_nodes")
            else:
                conn.execute(f"""INSERT INTO main.record_nodes
                    SELECT record_id,a_node FROM ({original_edges})
                    UNION SELECT record_id,b_node FROM ({original_edges})""")
            if conn.execute(
                "SELECT 1 FROM main.record_nodes m LEFT JOIN runtime.nodes n ON n.id=m.node_id WHERE n.id IS NULL LIMIT 1"
            ).fetchone():
                raise RuntimeError("Evidence contains a missing runtime node")
            pack_membership(conn)
            decoded = edge_sql("main", "runtime", packed=True)
            for a, b in ((original_edges, decoded), (decoded, original_edges)):
                if conn.execute(
                    f"SELECT * FROM ({a}) EXCEPT SELECT * FROM ({b}) LIMIT 1"
                ).fetchone():
                    raise RuntimeError("Evidence edges changed during pairing")
            conn.executemany(
                "INSERT OR REPLACE INTO main.metadata VALUES(?,?)",
                (
                    ("evidence_layout", EVIDENCE_LAYOUT),
                    ("storage_profile", rt.get("storage_profile", "unknown")),
                    ("edge_evidence_storage", "paired-record-nodes"),
                    ("record_storage", RECORD_STORAGE),
                    ("record_membership_storage", MEMBERSHIP_STORAGE),
                    ("paired_runtime_sha256", file_sha256(runtime)),
                    ("runtime_node_sha256", node_sha256(conn, "runtime")),
                ),
            )
            conn.execute("ANALYZE main")
            conn.commit()
            conn.execute("VACUUM main")
            if (
                conn.execute("PRAGMA main.integrity_check").fetchone() != ("ok",)
                or conn.execute("PRAGMA main.foreign_key_check").fetchall()
            ):
                raise RuntimeError("Paired evidence integrity check failed")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
