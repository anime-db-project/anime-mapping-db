from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from anime_mapping_db.anchors import materialize_anchor_index
from anime_mapping_db.config import mappings_db_path, mappings_evidence_db_path
from anime_mapping_db.pipeline.release import package_release
from anime_mapping_db.pipeline.updater import (
    mapping_status,
    update_mapping_database,
    update_if_stale,
)


def _previous_runtime(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".previous")


def _materialize(runtime: Path) -> dict[str, int]:
    previous = _previous_runtime(runtime)
    stats = materialize_anchor_index(
        runtime,
        previous_path=previous if previous.is_file() else None,
    )
    return stats.as_dict()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and package Anime Mapping DB")
    sub = parser.add_subparsers(dest="command", required=False)

    build = sub.add_parser("build", help="build or refresh local mapping databases")
    build.add_argument("--force", action="store_true", help="rebuild all sources")
    build.add_argument(
        "--snapshot-dir",
        type=Path,
        help="build offline from validated source snapshots",
    )

    sub.add_parser("status", help="print local database status")

    anchors = sub.add_parser("anchors", help="materialize stable project anchor IDs")
    anchors.add_argument("--runtime", type=Path, default=None)
    anchors.add_argument("--previous", type=Path, default=None)
    anchors.add_argument("--force", action="store_true")

    package = sub.add_parser("package-release", help="create release assets")
    package.add_argument("--tag", required=True, help="release tag written to manifest")
    package.add_argument("--output", type=Path, default=Path("release"))
    package.add_argument(
        "--workers",
        type=int,
        choices=(1, 2),
        default=1,
        help="bounded parallel packaging workers",
    )
    package.add_argument("--runtime", type=Path, default=None)
    package.add_argument("--evidence", type=Path, default=None)
    package.add_argument(
        "--modules", action="store_true", help="include modular SQLite assets"
    )

    profiles = sub.add_parser(
        "package-profiles",
        help="create optional core and evidence-graph files from a matched full release",
    )
    profiles.add_argument("--runtime", type=Path, required=True)
    profiles.add_argument("--evidence", type=Path, required=True)
    profiles.add_argument("--output", type=Path, required=True)

    exports = sub.add_parser(
        "export-formats", help="export a verified release to PostgreSQL/Parquet"
    )
    exports.add_argument("--runtime", type=Path, required=True)
    exports.add_argument("--evidence", type=Path, required=True)
    exports.add_argument("--output", type=Path, required=True)
    exports.add_argument(
        "--notices",
        type=Path,
        default=None,
        help="verified license files from the chosen release",
    )
    exports.add_argument(
        "--format", choices=("both", "postgresql", "parquet"), default="both"
    )
    exports.add_argument(
        "--category",
        choices=(
            "all",
            "core",
            "names",
            "urls",
            "catalogues",
            "provenance",
            "evidence",
        ),
        default="all",
    )

    resolve = sub.add_parser("resolve-json", help="resolve IDs and scoped references")
    resolve.add_argument("provider")
    resolve.add_argument("id")
    resolve.add_argument("--db", type=Path, default=None)

    args = parser.parse_args()
    command = args.command or "status"
    if command == "export-formats":
        from anime_mapping_db.storage.portable_exports import export_formats

        result = export_formats(
            args.runtime,
            args.evidence,
            args.output,
            format=args.format,
            category=args.category,
            notices_dir=args.notices,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return
    if command == "package-profiles":
        from anime_mapping_db.storage.profiles import package_profiles

        result = package_profiles(args.runtime, args.evidence, args.output)
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    if command == "resolve-json":
        from anime_mapping_db.extended_resolver import ExtendedResolver

        result = ExtendedResolver(args.db or mappings_db_path()).resolve(
            args.provider, args.id
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return
    if command == "status":
        print(
            json.dumps(mapping_status(), ensure_ascii=False, indent=2, sort_keys=True)
        )
        return
    if command == "build":
        logging.basicConfig(level=logging.INFO)
        if args.snapshot_dir is not None:
            stats = update_mapping_database(force=True, snapshot_dir=args.snapshot_dir)
        else:
            stats = (
                update_mapping_database(force=True) if args.force else update_if_stale()
            )
        runtime = mappings_db_path()
        anchor_stats = _materialize(runtime)
        payload = mapping_status()
        payload["anchors"] = anchor_stats
        if stats is not None:
            payload["build"] = {
                "datasets": stats.datasets,
                "records": stats.records,
                "evidence": stats.evidence,
                "edges": stats.edges,
                "accepted_edges": stats.accepted_edges,
                "conflicts": stats.conflicts,
            }
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return
    if command == "anchors":
        runtime = args.runtime or mappings_db_path()
        previous = args.previous
        if previous is None:
            candidate = _previous_runtime(runtime)
            previous = candidate if candidate.is_file() else None
        stats = materialize_anchor_index(
            runtime,
            previous_path=previous,
            force=bool(args.force),
        )
        print(json.dumps(stats.as_dict(), ensure_ascii=False, indent=2, sort_keys=True))
        return
    if command == "package-release":
        logging.basicConfig(level=logging.INFO)
        runtime = args.runtime or mappings_db_path()
        _materialize(runtime)
        manifest = package_release(
            runtime,
            args.evidence or mappings_evidence_db_path(),
            args.output,
            release_tag=args.tag,
            include_modules=args.modules,
            workers=args.workers,
        )
        print(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))
        return
    raise SystemExit(f"unknown command: {command}")


if __name__ == "__main__":
    main()
