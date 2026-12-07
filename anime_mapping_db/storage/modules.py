"""Category profiles sharing exact release-local identity and dataset dictionaries."""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import Executor, wait
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from anime_mapping_db.storage.paired_evidence import file_sha256
from anime_mapping_db.storage.profiles import create_core_profile

MODULE_PROFILE = "shared-registry-v1"
SHARED_TABLES = (
    "identity_namespace_dictionary",
    "identity_values",
    "metadata_dataset_dictionary",
    "source_namespaces",
    "source_identifier_keys",
    "identifier_namespaces",
    "source_registry",
    "entities",
    "anchor_redirects",
    "anchor_lineage",
)
MODULES = {
    "works": (
        (
            "metadata_work_format_dictionary",
            "metadata_work_relation_dictionary",
            "metadata_work_url_dictionary",
            "metadata_work_resource_dictionary",
            "metadata_work_name_dictionary",
            "franchise_group_assignments",
            "work_formats_packed",
            "work_relation_claims_packed",
            "work_resource_claims_packed",
            "work_entity_names_packed",
        ),
        (
            "work_formats",
            "work_relation_claims",
            "work_resource_claims",
            "work_entity_names",
            "franchises",
            "franchise_members",
            "franchise_groups",
            "franchise_group_members",
            "work_relation_anchors",
        ),
    ),
    "names": (
        (
            "metadata_language_dictionary",
            "metadata_text_dictionary",
            "metadata_claim_dictionary",
            "name_claim_sets",
            "name_claim_members",
            "title_names_grouped",
        ),
        (
            "title_names_packed",
            "title_names",
            "title_name_language_claims",
            "title_languages",
            "title_source_languages",
        ),
    ),
    "urls": (
        (
            "metadata_url_origin_dictionary",
            "metadata_url_path_dictionary",
            "metadata_url_provenance_dictionary",
            "title_url_parts_packed",
            "title_url_literal_lookup",
            "manual_url_domains",
            "manual_provider_origins",
            "manual_title_templates",
            "source_link_urls",
            "source_link_claims",
        ),
        (
            "title_url_parts",
            "title_urls",
            "manual_source_urls",
            "manual_url_templates",
            "source_urls",
            "url_templates",
            "source_url_catalogue",
            "url_template_catalogue",
            "source_links",
            "source_link_evidence",
        ),
    ),
    "catalogues": (
        (
            "metadata_scope_dictionary",
            "metadata_status_dictionary",
            "metadata_label_dictionary",
            "title_catalogue_references_packed",
            "source_references_packed",
            "identifier_aliases_packed",
            "identifier_labels_packed",
            "kodik_material_ids",
            "kodik_translation_types",
            "scoped_claim_dictionary",
            "scoped_anchor_link_claims_packed",
        ),
        (
            "title_catalogue_references",
            "source_references",
            "identifier_aliases",
            "typed_identifier_aliases",
            "identifier_labels",
            "typed_identifier_labels",
            "typed_source_references",
            "kodik_materials",
            "kodik_translations",
            "scoped_anchor_link_claims",
            "scoped_anchor_links",
        ),
    ),
    "provenance": (
        (
            "metadata_catalogue_sets",
            "metadata_catalogue_members",
            "metadata_catalogue_identity_sets",
        ),
        (
            "title_catalogue_ids",
            "identifier_provenance",
            "typed_identifier_registry",
            "unmatched_catalogue",
        ),
    ),
}


def q(name):
    return '"' + name.replace('"', '""') + '"'


def _connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def _attach(conn, path, alias):
    conn.execute(
        f"ATTACH DATABASE ? AS {alias}", (Path(path).resolve().as_uri() + "?mode=ro",)
    )


def _schema(conn):
    return {
        name: (kind, sql)
        for name, kind, sql in conn.execute(
            "SELECT name,type,sql FROM original.sqlite_master WHERE sql IS NOT NULL"
        )
    }


def _copy_table(conn, name, schema, shared=()):
    ddl = schema[name][1]
    external = []
    for _, _, parent, col, target, *_ in conn.execute(
        f"PRAGMA original.foreign_key_list({q(name)})"
    ):
        if parent in shared:
            external.append((parent, col, target))
            pattern = rf'\s+REFERENCES\s+"?{re.escape(parent)}"?\s*\(\s*"?{re.escape(target)}"?\s*\)'
            ddl, count = re.subn(pattern, "", ddl, count=1, flags=re.I)
            if not count:
                raise RuntimeError(f"Unsupported cross-module FK {name}.{col}")
    conn.execute(ddl)
    cols = ",".join(
        q(row[1])
        for row in conn.execute(f"PRAGMA main.table_xinfo({q(name)})")
        if row[6] == 0
    )
    conn.execute(
        f"INSERT INTO main.{q(name)}({cols}) SELECT {cols} FROM original.{q(name)}"
    )
    for idx, sql in conn.execute(
        "SELECT name,sql FROM original.sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
        (name,),
    ):
        conn.execute(sql)
    for parent, col, target in external:
        if conn.execute(
            f"SELECT 1 FROM main.{q(name)} m LEFT JOIN shared.{q(parent)} s ON s.{q(target)}=m.{q(col)} WHERE m.{q(col)} IS NOT NULL AND s.{q(target)} IS NULL LIMIT 1"
        ).fetchone():
            raise RuntimeError(f"Missing shared dictionary key: {name}.{col}")


def _same(conn, left, right):
    if (
        conn.execute(f"SELECT COUNT(*) FROM {left}").fetchone()
        != conn.execute(f"SELECT COUNT(*) FROM {right}").fetchone()
    ):
        raise RuntimeError(f"Module count mismatch: {left}")
    for a, b in ((left, right), (right, left)):
        if conn.execute(
            f"SELECT * FROM {a} EXCEPT SELECT * FROM {b} LIMIT 1"
        ).fetchone():
            raise RuntimeError(f"Module content mismatch: {left}")


def _metadata(conn, values):
    conn.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    conn.executemany("INSERT INTO metadata VALUES(?,?)", values.items())


def _finish(conn):
    conn.execute("ANALYZE main")
    conn.commit()
    conn.execute("VACUUM main")
    if (
        conn.execute("PRAGMA main.integrity_check").fetchone() != ("ok",)
        or conn.execute("PRAGMA main.foreign_key_check").fetchall()
    ):
        raise RuntimeError("Module integrity/FK validation failed")


def _views(conn, views):
    for name, ddl in views:
        if not re.match(
            r"^CREATE VIEW (?:IF NOT EXISTS )?" + re.escape(name) + r"\s+AS\b",
            ddl,
            re.I,
        ):
            raise RuntimeError(f"Unexpected module view DDL: {name}")
        conn.execute(
            re.sub(
                r"^CREATE VIEW (?:IF NOT EXISTS )?",
                "CREATE TEMP VIEW ",
                ddl,
                count=1,
                flags=re.I,
            )
        )


@contextmanager
def open_module(path: Path, registry: Path | None = None):
    """Open one category with its exact shared dictionary. No writes."""
    path = Path(path)
    registry = Path(registry) if registry else path.with_name("mappings-registry.db")
    with closing(_connect(path)) as conn:
        meta = dict(conn.execute("SELECT key,value FROM metadata"))
        if (
            meta.get("module_profile") != MODULE_PROFILE
            or meta.get("category") not in MODULES
        ):
            raise RuntimeError("Not a supported category module")
        if file_sha256(registry) != meta.get("registry_sha256"):
            raise RuntimeError("Module/registry checksum mismatch")
        _attach(conn, registry, "shared")
        shared = dict(conn.execute("SELECT key,value FROM shared.metadata"))
        for key in ("build_id", "runtime_sha256", "module_profile"):
            if shared.get(key) != meta.get(key):
                raise RuntimeError(f"Module/registry mismatch: {key}")
        views = conn.execute(
            "SELECT name,ddl FROM module_views ORDER BY ordinal"
        ).fetchall()
        allowed = set(MODULES[meta["category"]][1])
        if any(name not in allowed for name, _ in views):
            raise RuntimeError("Unexpected module view")
        _views(conn, views)
        conn.execute("PRAGMA query_only=ON")
        yield conn


def create_modules(runtime: Path, output: Path, *, executor: Executor | None = None):
    """Build Core plus a shared registry and four category files.

    Local cross-file references are checked at packaging; the registry hash
    binds them thereafter. Public IDs stay strings and AMDB IDs are nullable
    for catalogue-only identities. No new equivalence is inferred.
    """
    runtime, output = map(Path, (runtime, output))
    output.mkdir(parents=True, exist_ok=True)
    with closing(_connect(runtime)) as src:
        categories = tuple(
            c
            for c in MODULES
            if c != "works"
            or src.execute(
                "SELECT 1 FROM sqlite_master WHERE name='work_relation_claims'"
            ).fetchone()
        )
    names = ["core", "registry", *categories]
    paths = {name: output / f"mappings-{name}.db" for name in names}
    if any(p.exists() or p.resolve() == runtime.resolve() for p in paths.values()):
        raise ValueError("Module destinations must be new")
    with closing(_connect(runtime)) as src:
        meta = dict(src.execute("SELECT key,value FROM metadata"))
        if not meta.get("build_id"):
            raise RuntimeError("A module requires an explicit runtime build_id")
        if not src.execute(
            "SELECT 1 FROM sqlite_master WHERE name='identity_values'"
        ).fetchone():
            raise RuntimeError("Modules require a compact shared-identity runtime")
    common = {
        "module_profile": MODULE_PROFILE,
        "build_id": meta["build_id"],
        "runtime_sha256": file_sha256(runtime),
    }

    def timed(category, task, *args):
        started = time.monotonic()
        result = task(*args)
        logging.info("Module %s: %.2fs", category, time.monotonic() - started)
        return result

    def build_registry():
        with closing(
            sqlite3.connect(paths["registry"].resolve().as_uri(), uri=True)
        ) as conn:
            _attach(conn, runtime, "original")
            schema = _schema(conn)
            conn.execute("PRAGMA foreign_keys=ON")
            _metadata(conn, {**common, "category": "registry"})
            for name in SHARED_TABLES:
                if name in schema and schema[name][0] == "table":
                    _copy_table(conn, name, schema)
            from anime_mapping_db.source_identity import create_source_views

            create_source_views(conn)
            conn.execute(schema["metadata_identity_dictionary"][1])
            conn.execute("""CREATE TABLE identity_anchors(identity_id INTEGER PRIMARY KEY REFERENCES identity_values(id),
                anchor_id INTEGER NOT NULL REFERENCES entities(anchor_id))""")
            conn.execute("""INSERT INTO identity_anchors
                SELECT en.node_id,e.anchor_id FROM original.entity_nodes en JOIN original.entities e USING(entity_id)""")
            conn.execute(
                "CREATE INDEX identity_anchors_reverse ON identity_anchors(anchor_id)"
            )
            conn.execute("""CREATE VIEW nodes AS SELECT d.id,d.provider,d.external_id
                FROM metadata_identity_dictionary d JOIN identity_anchors a ON a.identity_id=d.id""")
            conn.execute("""CREATE VIEW entity_nodes AS SELECT e.entity_id,a.identity_id AS node_id
                FROM identity_anchors a JOIN entities e USING(anchor_id)""")
            _same(conn, "main.nodes", "original.nodes")
            _same(conn, "main.entity_nodes", "original.entity_nodes")
            conn.execute("""CREATE VIEW amdb_identities AS
                SELECT d.provider,d.external_id,a.anchor_id FROM metadata_identity_dictionary d
                LEFT JOIN identity_anchors a ON a.identity_id=d.id""")
            _same(
                conn,
                "main.metadata_identity_dictionary",
                "original.metadata_identity_dictionary",
            )
            if (
                conn.execute("SELECT COUNT(*) FROM identity_anchors").fetchone()
                != conn.execute("SELECT COUNT(*) FROM original.entity_nodes").fetchone()
            ):
                raise RuntimeError("AMDB membership count mismatch")
            for a, b in (
                (
                    "SELECT identity_id,anchor_id FROM main.identity_anchors",
                    "SELECT en.node_id,e.anchor_id FROM original.entity_nodes en JOIN original.entities e USING(entity_id)",
                ),
                (
                    "SELECT en.node_id,e.anchor_id FROM original.entity_nodes en JOIN original.entities e USING(entity_id)",
                    "SELECT identity_id,anchor_id FROM main.identity_anchors",
                ),
            ):
                if conn.execute(f"{a} EXCEPT {b} LIMIT 1").fetchone():
                    raise RuntimeError("AMDB membership changed")
            _finish(conn)
        registry_hash = file_sha256(paths["registry"])
        return {
            "name": paths["registry"].name,
            "sha256": registry_hash,
            "bytes": paths["registry"].stat().st_size,
        }

    def build_category(category, registry_hash):
        tables, views = MODULES[category]
        with closing(
            sqlite3.connect(paths[category].resolve().as_uri(), uri=True)
        ) as conn:
            # Shared attached before original, so unqualified view dependencies
            # always resolve to the intended registry rather than source.
            _attach(conn, paths["registry"], "shared")
            _attach(conn, runtime, "original")
            schema = _schema(conn)
            conn.execute("PRAGMA foreign_keys=ON")
            _metadata(
                conn,
                {**common, "category": category, "registry_sha256": registry_hash},
            )
            conn.execute(
                "CREATE TABLE module_views(ordinal INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,ddl TEXT NOT NULL)"
            )
            for table in tables:
                if table in schema:
                    _copy_table(conn, table, schema, SHARED_TABLES)
            definitions = [(name, schema[name][1]) for name in views if name in schema]
            conn.executemany(
                "INSERT INTO module_views VALUES(?,?,?)",
                ((i, name, ddl) for i, (name, ddl) in enumerate(definitions)),
            )
            _finish(conn)
        # Verify with only the exact registry attached, then add original
        # in a separate connection for full equality checks.
        with open_module(paths[category], paths["registry"]) as conn:
            for name, _ in definitions:
                conn.execute(f"SELECT * FROM temp.{q(name)} LIMIT 1").fetchall()
        with closing(_connect(paths[category])) as conn:
            _attach(conn, paths["registry"], "shared")
            _views(conn, definitions)
            _attach(conn, runtime, "original")
            for name, _ in definitions:
                _same(conn, f"temp.{q(name)}", f"original.{q(name)}")
        return {
            "name": paths[category].name,
            "sha256": file_sha256(paths[category]),
            "bytes": paths[category].stat().st_size,
            "registry_sha256": registry_hash,
            "views": [name for name, _ in definitions],
        }

    results = {}
    pending = []
    try:
        if executor is None:
            results["core"] = timed("core", create_core_profile, runtime, paths["core"])
            results["registry"] = timed("registry", build_registry)
            for category in categories:
                results[category] = timed(
                    category, build_category, category, results["registry"]["sha256"]
                )
        else:
            registry = executor.submit(timed, "registry", build_registry)
            pending.append(registry)
            core = executor.submit(
                timed, "core", create_core_profile, runtime, paths["core"]
            )
            pending.append(core)
            results["registry"] = registry.result()
            category_futures = {}
            for category in categories:
                future = executor.submit(
                    timed,
                    category,
                    build_category,
                    category,
                    results["registry"]["sha256"],
                )
                pending.append(future)
                category_futures[category] = future
            results["core"] = core.result()
            for category, future in category_futures.items():
                results[category] = future.result()
        return {
            "profile": MODULE_PROFILE,
            **common,
            "modules": {name: results[name] for name in names},
        }
    except BaseException:
        # Never delete a file while another worker can still be writing it.
        for future in pending:
            future.cancel()
        wait(pending)
        for path in paths.values():
            path.unlink(missing_ok=True)
        raise
