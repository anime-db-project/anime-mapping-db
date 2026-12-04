"""Portable logical exports; SQLite remains the canonical resolver database."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import tarfile
import tempfile
import time
import uuid
from contextlib import ExitStack, closing
from pathlib import Path

from anime_mapping_db.storage.paired_evidence import (
    file_sha256,
    open_evidence,
    _check_generation,
)

EXPORT_PROFILE = "logical-tables-v1"
PG_IMAGE = "postgres:17-alpine"
BATCH = 8192
COMMON = (
    "metadata",
    "metadata_identity_dictionary",
    "nodes",
    "entities",
    "entity_nodes",
    "anchor_redirects",
    "anchor_lineage",
    "identifier_namespaces",
    "source_namespaces",
    "source_identifier_types",
    "source_registry",
)
CATEGORIES = {
    "works": (
        "work_relation_claims",
        "work_resource_claims",
        "work_match_facts",
        "work_entity_names",
        "franchises",
        "franchise_members",
        "franchise_group_assignments",
        "franchise_groups",
        "franchise_group_members",
        "work_relation_anchors",
    ),
    "core": (
        "edges",
        "conflicts",
        "mapping_overrides",
        "mapping_override_history",
        "ambiguity_source_snapshots",
        "ambiguity_scope_claims",
        "ambiguity_classifications",
    ),
    "names": ("title_names", "title_name_language_claims"),
    "urls": (
        "title_url_parts",
        "manual_url_domains",
        "manual_provider_origins",
        "manual_title_templates",
        "source_link_urls",
        "source_link_claims",
        "source_links",
        "source_link_evidence",
    ),
    "catalogues": (
        "title_catalogue_references",
        "source_references",
        "identifier_aliases",
        "typed_identifier_aliases",
        "identifier_labels",
        "typed_identifier_labels",
        "typed_source_references",
        "kodik_material_ids",
        "kodik_translation_types",
        "scoped_anchor_link_claims",
    ),
    "provenance": (
        "title_catalogue_ids",
        "identifier_provenance",
        "typed_identifier_registry",
        "unmatched_catalogue",
    ),
}
EVIDENCE = (
    "metadata",
    "datasets",
    "evidence_groups",
    "records",
    "record_nodes",
    "identifier_only_observations",
)
NUMERIC = {
    "id",
    "entity_id",
    "anchor_id",
    "target_anchor_id",
    "source_franchises",
    "node_id",
    "a_node",
    "b_node",
    "source_node",
    "record_id",
    "dataset_id",
    "evidence_group_id",
    "confidence",
    "evidence_count",
    "evidence_group_count",
    "max_weight",
    "weight",
    "record_count",
    "old_anchor_id",
    "new_anchor_id",
    "domain_id",
    "preferred",
    "is_primary",
    "proof_dataset",
    "covered_candidates",
    "dataset_code",
    "covered_count",
    "candidate_count",
    "scope_count",
}
# An integer dataset key only occurs in these particular graph tables.
NUMERIC_DATASET = {"ambiguity_source_snapshots", "ambiguity_scope_claims"}


def q(name):
    return '"' + name.replace('"', '""') + '"'


def relation_exists(conn, table):
    return (
        conn.execute(
            "SELECT 1 FROM main.sqlite_master WHERE name=? AND type IN ('table','view')",
            (table,),
        ).fetchone()
        is not None
    )


def specs(rt, ev, category):
    if category not in ("all", "evidence", *CATEGORIES):
        raise ValueError(f"Unknown category {category}")
    runtime = COMMON + tuple(
        t
        for name, tables in CATEGORIES.items()
        if category in ("all", name)
        for t in tables
    )
    for schema, conn, tables in (
        ("runtime", rt, runtime),
        ("evidence", ev, EVIDENCE if category in ("all", "evidence") else ()),
    ):
        for table in dict.fromkeys(tables):
            if not relation_exists(conn, table):
                continue
            columns = []
            for row in conn.execute(f"PRAGMA main.table_info({q(table)})"):
                name, declared = row[1], row[2].upper()
                integer = "INT" in declared or (
                    not declared
                    and (
                        name in NUMERIC
                        or (name == "dataset" and table in NUMERIC_DATASET)
                    )
                )
                columns.append((name, "bigint" if integer else "text"))
            yield schema, conn, table, columns


def batches(conn, table, columns):
    cur = conn.execute(
        f"SELECT {','.join(q(name) for name, _ in columns)} FROM main.{q(table)}"
    )
    while rows := cur.fetchmany(BATCH):
        for row in rows:
            for value, (_, kind) in zip(row, columns, strict=True):
                if value is not None and type(value) is not (
                    int if kind == "bigint" else str
                ):
                    raise RuntimeError(
                        f"Unexpected logical type in {table}: {type(value)} for {kind}"
                    )
        yield rows


class Digest:
    """Order-independent row multiset fingerprint with count and two accumulators."""

    def __init__(self):
        self.count = 0
        self.total = 0
        self.xor = 0

    def add(self, rows):
        for row in rows:
            raw = json.dumps(
                list(row), ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            value = int.from_bytes(hashlib.sha256(raw).digest(), "big")
            self.count += 1
            self.total = (self.total + value) % (1 << 256)
            self.xor ^= value

    def result(self):
        return {
            "rows": self.count,
            "sum_sha256": f"{self.total:064x}",
            "xor_sha256": f"{self.xor:064x}",
        }


def pg_text(value):
    if value is None:
        return r"\N"
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\t", r"\t")
        .replace("\n", r"\n")
        .replace("\r", r"\r")
    )


def _checked(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def _pg_export(items, out, metadata):
    # No host ports, no external network, no host mounts, disposable DB only.
    container = "amdb-export-" + uuid.uuid4().hex[:16]
    _checked(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--network",
            "none",
            "--memory",
            "2g",
            "--cpus",
            "2",
            "--name",
            container,
            "-e",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            PG_IMAGE,
        ],
        stdout=subprocess.DEVNULL,
    )

    def cmd(*args):
        return ["docker", "exec", "-i", container, *args]

    try:
        # Wait for the final postmaster (initdb's temporary server has no TCP).
        for _ in range(90):
            if (
                subprocess.run(
                    cmd("pg_isready", "-h", "127.0.0.1", "-U", "postgres"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                == 0
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Isolated PostgreSQL did not become ready")
        _checked(cmd("createdb", "-U", "postgres", "mapping"))
        result = {}
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(
                cmd(
                    "psql",
                    "-X",
                    "-q",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-U",
                    "postgres",
                    "-d",
                    "mapping",
                ),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=err,
            )
            try:

                def write(line):
                    proc.stdin.write(line.encode("utf-8"))

                write(
                    "SET client_encoding='UTF8'; CREATE SCHEMA runtime; CREATE SCHEMA evidence;\n"
                )
                for schema, conn, table, columns in items:
                    target = f"{q(schema)}.{q(table)}"
                    write(
                        f"CREATE TABLE {target}("
                        + ",".join(f"{q(name)} {kind}" for name, kind in columns)
                        + ");\n"
                    )
                    write(f"COPY {target} FROM STDIN;\n")
                    digest = Digest()
                    for rows in batches(conn, table, columns):
                        digest.add(rows)
                        write(
                            "".join(
                                "\t".join(pg_text(v) for v in row) + "\n"
                                for row in rows
                            )
                        )
                    write("\\.\n")
                    result[f"{schema}.{table}"] = {
                        **digest.result(),
                        "columns": columns,
                    }
                # Targeted lookup indexes, not a byte-for-byte SQLite schema.
                for key, cols in {
                    "runtime.nodes": ("provider", "external_id"),
                    "runtime.metadata_identity_dictionary": ("provider", "external_id"),
                    "runtime.entities": ("anchor_id",),
                    "runtime.entity_nodes": ("node_id",),
                    "runtime.edges": ("a_node", "b_node"),
                    "runtime.conflicts": ("source_node", "target_provider"),
                    "runtime.title_names": ("normalized_name", "language"),
                    "runtime.title_url_parts": ("provider", "external_id"),
                    "runtime.identifier_provenance": ("provider", "external_id"),
                    "evidence.records": ("dataset_id", "id"),
                    "evidence.record_nodes": ("record_id", "node_id"),
                }.items():
                    if key in result:
                        schema, table = key.split(".")
                        write(
                            f"CREATE INDEX ON {q(schema)}.{q(table)}("
                            + ",".join(q(c) for c in cols)
                            + ");\n"
                        )
                if "runtime.edges" in result:
                    write("CREATE INDEX ON runtime.edges(b_node,a_node);\n")
                write("ANALYZE;\n")
                proc.stdin.close()
                if proc.wait() != 0:
                    err.seek(0)
                    raise RuntimeError(err.read().decode("utf-8", "replace"))
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
                err.seek(0)
                print(err.read().decode("utf-8", "replace"))
                raise
        with out.open("wb") as file:
            _checked(
                cmd(
                    "pg_dump",
                    "-U",
                    "postgres",
                    "--no-owner",
                    "--no-privileges",
                    "-Fc",
                    "mapping",
                ),
                stdout=file,
            )
        # Verify the actual dump, not just the intermediate loaded database.
        _checked(cmd("createdb", "-U", "postgres", "restored"))
        with out.open("rb") as file:
            _checked(
                cmd(
                    "pg_restore",
                    "-U",
                    "postgres",
                    "--no-owner",
                    "--no-privileges",
                    "--exit-on-error",
                    "-d",
                    "restored",
                ),
                stdin=file,
            )
        for key, item in result.items():
            schema, table = key.split(".")
            cols = ",".join(q(name) for name, _ in item["columns"])
            sql = f"SELECT json_build_array({cols})::text FROM {q(schema)}.{q(table)}"
            digest = Digest()
            with subprocess.Popen(
                cmd(
                    "psql",
                    "-X",
                    "-A",
                    "-t",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-U",
                    "postgres",
                    "-d",
                    "restored",
                    "-c",
                    sql,
                ),
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            ) as p:
                for line in p.stdout:
                    digest.add([json.loads(line)])
                if p.wait() != 0:
                    raise RuntimeError(f"PostgreSQL restore read failed: {key}")
            if digest.result() != {k: item[k] for k in digest.result()}:
                raise RuntimeError(f"PostgreSQL restored values differ: {key}")
        return result
    finally:
        subprocess.run(
            ["docker", "rm", "-f", container],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _parquet_export(items, out, metadata, notices):
    import pyarrow as pa
    import pyarrow.parquet as pq

    result = {}
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp)
        for schema, conn, table, columns in items:
            target = root / schema / f"{table}.parquet"
            target.parent.mkdir(parents=True, exist_ok=True)
            pa_schema = pa.schema(
                [
                    (name, pa.int64() if kind == "bigint" else pa.string())
                    for name, kind in columns
                ]
            )
            digest = Digest()
            with pq.ParquetWriter(
                target, pa_schema, compression="zstd", compression_level=9
            ) as writer:
                for rows in batches(conn, table, columns):
                    digest.add(rows)
                    arrays = [
                        pa.array(values, type=field.type)
                        for values, field in zip(zip(*rows), pa_schema, strict=True)
                    ]
                    writer.write_batch(
                        pa.RecordBatch.from_arrays(arrays, schema=pa_schema)
                    )
            restored = Digest()
            for batch in pq.ParquetFile(target).iter_batches(batch_size=BATCH):
                arrays = [col.to_pylist() for col in batch.columns]
                restored.add(zip(*arrays))
            if restored.result() != digest.result():
                raise RuntimeError(f"Parquet roundtrip differs: {schema}.{table}")
            result[f"{schema}.{table}"] = {**digest.result(), "columns": columns}
        (root / "manifest.json").write_text(
            json.dumps({**metadata, "tables": result}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        with tarfile.open(out, "w") as archive:
            for file in sorted(root.rglob("*")):
                if file.is_file():
                    archive.add(file, arcname=str(file.relative_to(root)))
            for file in notices:
                archive.add(file, arcname=file.name)
    return result


def export_formats(
    runtime: Path,
    evidence: Path,
    output: Path,
    *,
    format="both",
    category="all",
    notices_dir: Path | None = None,
):
    runtime, evidence, output = map(Path, (runtime, evidence, output))
    if format not in ("postgresql", "parquet", "both"):
        raise ValueError("Unsupported export format")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Portable export output must be empty")
    metadata = {
        "profile": EXPORT_PROFILE,
        "category": category,
        "runtime_sha256": file_sha256(runtime),
        "evidence_sha256": file_sha256(evidence),
    }
    notices_root = (
        Path(notices_dir) if notices_dir else Path(__file__).resolve().parents[2]
    )
    notices = [
        notices_root / name
        for name in ("LICENSE", "DATA_LICENSE.md", "THIRD_PARTY_NOTICES.md")
    ]
    if not all(p.is_file() for p in notices):
        raise RuntimeError("Export requires all project license notices")
    targets = []
    result = {}
    try:
        with ExitStack() as stack:
            rt = stack.enter_context(
                closing(
                    sqlite3.connect(runtime.resolve().as_uri() + "?mode=ro", uri=True)
                )
            )
            ev = stack.enter_context(open_evidence(evidence, runtime))
            rtmeta = dict(rt.execute("SELECT key,value FROM metadata"))
            if not rtmeta.get("build_id"):
                raise RuntimeError("Portable export requires a verified build_id")
            _check_generation(
                dict(ev.execute("SELECT key,value FROM main.metadata")), rtmeta
            )
            metadata["build_id"] = rtmeta["build_id"]
            metadata["licenses"] = {p.name: file_sha256(p) for p in notices}
            items = list(specs(rt, ev, category))
            for kind in ("postgresql", "parquet") if format == "both" else (format,):
                suffix = "pg.dump" if kind == "postgresql" else "parquet.tar"
                path = output / f"mappings-{category}.{suffix}"
                if path.exists():
                    raise ValueError(f"Export already exists: {path}")
                targets.append(path)
                tables = (
                    _pg_export(items, path, metadata)
                    if kind == "postgresql"
                    else _parquet_export(items, path, metadata, notices)
                )
                result[kind] = {
                    "name": path.name,
                    "size": path.stat().st_size,
                    "sha256": file_sha256(path),
                    "tables": tables,
                }
        manifest = output / "exports.json"
        if manifest.exists():
            raise ValueError("Export manifest already exists")
        targets.append(manifest)
        manifest.write_text(
            json.dumps({**metadata, "exports": result}, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        import shutil

        for notice in notices:
            dst = output / notice.name
            if dst.exists():
                raise ValueError("Export notice already exists")
            targets.append(dst)
            shutil.copyfile(notice, dst)
        (output / "SHA256SUMS").write_text(
            "".join(f"{file_sha256(p)}  {p.name}\n" for p in targets), encoding="utf-8"
        )
        return {**metadata, "exports": result}
    except BaseException:
        for path in targets:
            path.unlink(missing_ok=True)
        raise
