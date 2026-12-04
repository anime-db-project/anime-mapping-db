"""Optional, independently verified distribution profiles.

Full releases stay the canonical standalone artifacts. The core profile is
for direct lookup/anchors/ambiguity, not a replacement for the catalogue.
The evidence-graph profile retains graph provenance and requires the matched
full runtime for metadata provenance. Neither changes the canonical files.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from anime_mapping_db.storage.identity_storage import graph_fk_ddl
from anime_mapping_db.storage.paired_evidence import is_paired, open_evidence

CORE_TABLES = (
    "metadata",
    "nodes",
    "edges",
    "conflicts",
    "mapping_overrides",
    "mapping_override_history",
    "entities",
    "entity_nodes",
    "anchor_redirects",
    "anchor_lineage",
    "ambiguity_source_snapshots",
    "ambiguity_scope_claims",
    "ambiguity_classifications",
    "source_namespaces",
    "source_identifier_keys",
    "identifier_namespaces",
    "kodik_material_ids",
)
CORE_VIEWS = ("typed_ambiguity_relations", "ambiguous_mapping_routes")
EVIDENCE_TABLES = (
    "metadata",
    "datasets",
    "nodes",
    "evidence_groups",
    "records",
    "record_nodes",
)
EVIDENCE_VIEWS = ("edge_evidence",)


def _sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _same(conn, table, a="main", b="original"):
    for left, right in ((a, b), (b, a)):
        if conn.execute(
            f'SELECT * FROM {left}."{table}" EXCEPT SELECT * FROM {right}."{table}" LIMIT 1'
        ).fetchone():
            raise RuntimeError(f"Profile differs: {table}")


def _schema(conn):
    return {
        name: (kind, sql)
        for name, kind, sql in conn.execute(
            "SELECT name,type,sql FROM original.sqlite_master WHERE sql IS NOT NULL"
        )
    }


def _copy_profile(
    source, target, tables, views, *, kind, aliases=False, matched_runtime=None
):
    source, target = Path(source), Path(target)
    if not source.is_file() or target.exists() or source.resolve() == target.resolve():
        raise ValueError("A profile requires an existing source and a new destination")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(target.resolve().as_uri(), uri=True)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "ATTACH DATABASE ? AS original",
                (source.resolve().as_uri() + "?mode=ro",),
            )
            schema = _schema(conn)
            required = (
                set(EVIDENCE_TABLES) | set(EVIDENCE_VIEWS)
                if matched_runtime is not None
                else {
                    "metadata",
                    "nodes",
                    "edges",
                    "conflicts",
                    "mapping_overrides",
                    "entities",
                    "entity_nodes",
                    "anchor_redirects",
                }
            )
            if missing := required - schema.keys():
                raise RuntimeError(f"Missing profile inputs: {sorted(missing)}")
            if aliases and schema["edges"][0] == "view":
                tables = tuple(t for t in tables if t != "edges")
                tables = (*tables, "edge_metric_dictionary", "edges_packed")
                views = (*views, "edges")
            if aliases and schema.get("ambiguity_scope_claims", ("", ""))[0] == "view":
                tables = tuple(t for t in tables if t != "ambiguity_scope_claims")
                tables = (
                    *tables,
                    "ambiguity_scope_dictionary",
                    "ambiguity_range_dictionary",
                    "ambiguity_scope_claims_packed",
                )
                views = (*views, "ambiguity_scope_claims")
            if aliases and schema.get("identifier_namespaces", ("", ""))[0] == "view":
                tables = tuple(t for t in tables if t != "identifier_namespaces")
            shared_nodes = aliases and schema["nodes"][0] == "view"
            copied = []
            # Preserve the source table's DDL and all its explicit indexes.
            for table in tables:
                if table not in schema:
                    continue
                if table == "nodes" and shared_nodes:
                    conn.execute(
                        "CREATE TABLE nodes(id INTEGER PRIMARY KEY,provider TEXT NOT NULL,"
                        "external_id TEXT NOT NULL,UNIQUE(provider,external_id))"
                    )
                else:
                    if schema[table][0] != "table":
                        raise RuntimeError(f"Unsupported source profile table: {table}")
                    ddl = schema[table][1]
                    conn.execute(graph_fk_ddl(ddl, "nodes") if shared_nodes else ddl)
                writable = ",".join(
                    '"' + row[1].replace('"', '""') + '"'
                    for row in conn.execute(f'PRAGMA main.table_xinfo("{table}")')
                    if row[6] == 0
                )
                conn.execute(
                    f'INSERT INTO "{table}"({writable}) SELECT {writable} FROM original."{table}"'
                )
                copied.append(table)
            if aliases and "identifier_aliases" in schema:
                conn.executescript("""
                    CREATE TABLE identifier_aliases(
                        namespace TEXT NOT NULL, external_id TEXT NOT NULL,
                        canonical_provider TEXT NOT NULL, canonical_id TEXT NOT NULL,
                        status TEXT NOT NULL, dataset TEXT NOT NULL,
                        PRIMARY KEY(namespace,external_id,canonical_provider,canonical_id)
                    ) WITHOUT ROWID;
                    CREATE INDEX identifier_aliases_canonical ON identifier_aliases(canonical_provider,canonical_id);
                """)
                conn.execute(
                    "INSERT INTO identifier_aliases SELECT * FROM original.identifier_aliases"
                )
                copied.append("identifier_aliases")
            for name, table, sql in conn.execute(
                "SELECT name,tbl_name,sql FROM original.sqlite_master WHERE type='index' AND sql IS NOT NULL"
            ):
                if table in copied and table != "identifier_aliases":
                    conn.execute(sql)
            for view in views:
                if view in schema:
                    conn.execute(schema[view][1])
            if aliases:
                from anime_mapping_db.source_identity import create_source_views

                create_source_views(conn)
            for table in copied:
                _same(conn, table)
            for view in views:
                if view in schema:
                    _same(conn, view)
            if matched_runtime is not None:
                conn.execute(
                    "ATTACH DATABASE ? AS runtime",
                    (matched_runtime.resolve().as_uri() + "?mode=ro",),
                )
                _same(conn, "nodes", "original", "runtime")
                # All omitted logical metadata must exist with identical rows in
                # runtime. Compare the public views, not implementation details.
                for table in (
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
                    "work_resource_claims",
                    "work_match_facts",
                    "work_entity_names",
                ):
                    if table in schema:
                        exists = conn.execute(
                            "SELECT 1 FROM runtime.sqlite_master WHERE name=?", (table,)
                        ).fetchone()
                        if exists:
                            _same(conn, table, "original", "runtime")
                        elif conn.execute(
                            f'SELECT 1 FROM original."{table}" LIMIT 1'
                        ).fetchone():
                            raise RuntimeError(
                                f"Nonempty evidence metadata not present in Full: {table}"
                            )
                metadata = dict(conn.execute("SELECT key,value FROM original.metadata"))
                runtime_meta = dict(
                    conn.execute("SELECT key,value FROM runtime.metadata")
                )
                for key in (
                    "built_at",
                    "datasets",
                    "records",
                    "evidence",
                    "edges",
                    "accepted_edges",
                    "conflicts",
                ):
                    if metadata.get(key) != runtime_meta.get(key):
                        raise RuntimeError(f"Runtime/evidence differ in {key}")
                if metadata.get("build_id") != runtime_meta.get("build_id"):
                    raise RuntimeError("Runtime/evidence generation differs")
                # For legacy pairs, exact node/metadata comparisons plus file
                # hashes establish the pairing; future builds also have build_id.
                conn.execute(
                    "INSERT OR REPLACE INTO metadata VALUES('paired_runtime_sha256',?)",
                    (_sha(matched_runtime),),
                )
            conn.execute(
                "INSERT OR REPLACE INTO metadata VALUES('distribution_profile',?)",
                (kind,),
            )
            conn.execute(
                "INSERT OR REPLACE INTO metadata VALUES('source_asset_sha256',?)",
                (_sha(source),),
            )
            conn.execute("ANALYZE main")
            conn.commit()
            conn.execute("VACUUM main")
            if (
                conn.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                or conn.execute("PRAGMA foreign_key_check").fetchall()
            ):
                raise RuntimeError("Profile integrity or foreign keys failed")
        return {
            "name": target.name,
            "bytes": target.stat().st_size,
            "sha256": _sha(target),
            "profile": kind,
        }
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def create_core_profile(runtime: Path, destination: Path) -> dict:
    return _copy_profile(
        runtime, destination, CORE_TABLES, CORE_VIEWS, kind="core-v1", aliases=True
    )


def create_evidence_graph_profile(
    runtime: Path, evidence: Path, destination: Path
) -> dict:
    return _copy_profile(
        evidence,
        destination,
        EVIDENCE_TABLES,
        EVIDENCE_VIEWS,
        kind="evidence-graph-v1",
        matched_runtime=Path(runtime),
    )


def package_profiles(runtime: Path, evidence: Path, output: Path) -> dict:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    core = create_core_profile(runtime, output / "mappings-core.db")
    with closing(
        sqlite3.connect(Path(evidence).resolve().as_uri() + "?mode=ro", uri=True)
    ) as conn:
        paired = is_paired(conn)
    assets = [core]
    if paired:
        with open_evidence(evidence, runtime):
            pass
    else:
        assets.append(
            create_evidence_graph_profile(
                runtime, evidence, output / "mappings-evidence-graph.db"
            )
        )
    payload = {
        "runtime_sha256": _sha(Path(runtime)),
        "evidence_sha256": _sha(Path(evidence)),
        "assets": assets,
        "evidence_already_paired": paired,
        "note": "The canonical evidence asset uses the matched Full runtime; no duplicate evidence graph is needed."
        if paired
        else "Full runtime remains required for names, URL and catalogue provenance.",
    }
    (output / "profiles.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    return payload
