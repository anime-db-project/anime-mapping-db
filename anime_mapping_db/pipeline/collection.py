"""Fan out source collection and assemble one validated release input snapshot."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from anime_mapping_db.config.robots_permissions import permission_fingerprint
from anime_mapping_db.pipeline.collection_failures import INCREMENTAL_PARTIAL_IMPORTERS
from anime_mapping_db.reporting.catalogue_report import catalogue_stats, shrink_reason
from anime_mapping_db.config import SOURCE_SPECS, MappingSourceSpec, source_preflight
from anime_mapping_db.pipeline.release import source_fingerprint
from anime_mapping_db.pipeline.snapshots import (
    _filename,
    collect,
    load_snapshot,
    payload_filename,
)
from anime_mapping_db.pipeline.updater import _utc_now
from anime_mapping_db.pipeline.upstream_versions import discover, supports
from anime_mapping_db.pipeline.parser_versions import parser_revision
from anime_mapping_db.pipeline.collection_policy import uses_previous_snapshot
from anime_mapping_db.pipeline.http_validators import supports_http, validated


def source_key(spec: MappingSourceSpec) -> str:
    return _filename(spec).removesuffix(".data")


def _previous_outcomes(directory: Path | None) -> dict:
    if directory is None or not (directory / "collection-report.json").exists():
        return {}
    report = json.loads((directory / "collection-report.json").read_text("utf-8"))
    return {
        item["source"]: {
            **item,
            "last_attempted_at": item.get("last_attempted_at", report["checked_at"]),
        }
        for item in report["sources"]
    }


def _due(spec: MappingSourceSpec, old: dict, now: datetime) -> bool:
    if spec.importer == "titles_animevost" and old.get(
        "details_permission_confirmed", False
    ) != (os.environ.get("MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED") == "1"):
        return True
    if old.get("robots_permission_fingerprint") != permission_fingerprint(
        spec.importer
    ):
        return True
    if old.get("status") in {
        "missing_api_key",
        "permission_not_confirmed",
        "missing_source_url",
        "missing_source_ids",
        "source_suspended",
    }:
        return True
    if not old or not spec.collection_interval_hours:
        return True
    if old.get("source_url", spec.url) != spec.url:
        return True
    last = old.get("last_attempted_at")
    if not last:
        return True
    try:
        checked = datetime.fromisoformat(last.replace("Z", "+00:00"))
        age = (now - checked).total_seconds()
    except (ValueError, TypeError, AttributeError):
        return True
    interval = (
        min(spec.collection_interval_hours, 24)
        if old.get("status") in {"retained", "unavailable"} or old.get("failure")
        else spec.collection_interval_hours
    )
    reason = (old.get("failure") or {}).get("reason")
    restricted = reason in {
        "access_denied",
        "robots_denied",
        "robots_invalid",
        "robots_unverified",
        "authentication_required",
        "permission_not_confirmed",
    }
    if restricted:
        interval = max(interval, spec.collection_interval_hours, 168)
    else:
        # Legacy reports have revision 1. Only a source-specific parser
        # change, not any commit, invalidates the last attempt.
        if old.get("attempted_parser_revision", 1) != parser_revision(spec.importer):
            return True
        if old.get("partial_snapshot"):
            interval = min(interval, 24)
    return age < 0 or age >= interval * 3600


def matrix(
    specs: tuple[MappingSourceSpec, ...],
    previous: Path | None = None,
    *,
    force: bool = False,
    now: datetime | None = None,
) -> dict:
    old = _previous_outcomes(previous)
    # The assembler will validate the selected payload again by SHA-256.
    prior_entries = {}
    if previous is not None and (previous / "manifest.json").is_file():
        prior_entries = {
            item["name"]: item
            for item in json.loads((previous / "manifest.json").read_text("utf-8"))[
                "sources"
            ]
        }
    now = now or datetime.now(timezone.utc)
    return {
        "include": [
            {
                "name": spec.name,
                "importer": spec.importer,
                "key": source_key(spec),
                "mode": spec.collection_mode,
                "restore_previous": uses_previous_snapshot(spec.importer),
                "due": force or _due(spec, old.get(spec.name, {}), now),
                "interval_hours": spec.collection_interval_hours,
                "upstream_state": (
                    json.dumps(
                        {
                            "revision": prior_entries.get(spec.name, {}).get(
                                "upstream_revision"
                            ),
                            "sha256": prior_entries.get(spec.name, {}).get("sha256"),
                            "parser_revision": prior_entries.get(spec.name, {}).get(
                                "parser_revision", 1
                            ),
                            "http_validator": prior_entries.get(spec.name, {}).get(
                                "http_validator"
                            ),
                        }
                    )
                    if (supports(spec) or supports_http(spec))
                    and not force
                    and prior_entries.get(spec.name, {}).get("url") == spec.url
                    else ""
                ),
            }
            for spec in specs
        ]
    }


def collect_one(
    directory: Path,
    spec: MappingSourceSpec,
    *,
    deferred: bool = False,
    previous_directory: Path | None = None,
    check_upstream: bool = False,
    upstream_state: dict | None = None,
) -> dict:
    revision = None
    reason = source_preflight(spec) or ("deferred" if deferred else None)
    if reason is None and check_upstream and supports(spec):
        revision = discover(spec)
        if (
            revision is not None
            and upstream_state
            and upstream_state.get("revision") == revision.token
            and upstream_state.get("parser_revision", 1)
            == parser_revision(spec.importer)
            and isinstance(upstream_state.get("sha256"), str)
            and len(upstream_state["sha256"]) == 64
        ):
            reason = "unchanged_upstream"
    if reason:
        logging.info("Skipping %s: %s", spec.name, reason)
        directory.mkdir(parents=True, exist_ok=True)
        manifest = {
            "version": 1,
            "sources": [],
            "source_fingerprint": source_fingerprint([]),
        }
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (directory / "collection-report.json").write_text(
            json.dumps(
                {
                    "checked_at": _utc_now(),
                    "sources": [
                        {
                            "source": spec.name,
                            "status": reason,
                            "bytes": 0,
                            **(
                                {
                                    "upstream_revision": revision.token,
                                    "previous_sha256": upstream_state["sha256"],
                                }
                                if reason == "unchanged_upstream"
                                else {}
                            ),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return manifest
    # A network failure is an outcome, not a failed matrix job. The assembler
    # enforces required sources after it has access to the previous snapshot.
    return collect(
        directory,
        (replace(spec, required=False),),
        previous_directory=previous_directory,
        upstream_revision=revision,
        http_state=upstream_state if check_upstream and supports_http(spec) else None,
    )


def assemble(
    directory: Path,
    parts: Path,
    specs: tuple[MappingSourceSpec, ...],
    *,
    allow_shrink: frozenset[str] = frozenset(),
) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    previous = {}
    if (directory / "manifest.json").exists():
        previous = load_snapshot(
            directory,
            tuple(replace(spec, required=False) for spec in specs),
            allow_spec_changes=True,
        )

    previous_outcomes = _previous_outcomes(directory)

    # Validate every part before making any changes to the combined snapshot.
    entries = []
    outcomes = []
    copies = []
    for spec in specs:
        part = parts / f"mapping-source-{source_key(spec)}"
        report = json.loads((part / "collection-report.json").read_text("utf-8"))
        result = report["sources"]
        if len(result) != 1 or result[0]["source"] != spec.name:
            raise ValueError(f"Unexpected source report for {spec.name}")
        status = result[0]["status"]
        # Accept historical bootstrap artifacts for backward compatibility only.
        if status not in {
            "updated",
            "unchanged",
            "unchanged_upstream",
            "unchanged_http",
            "bootstrap",
            "partial",
            "unavailable",
            "deferred",
            "missing_api_key",
            "permission_not_confirmed",
            "missing_source_url",
            "missing_source_ids",
            "source_suspended",
        }:
            raise ValueError(f"Invalid collection status for {spec.name}")
        if status == "partial" and (
            spec.importer not in INCREMENTAL_PARTIAL_IMPORTERS
            or not result[0].get("failure")
        ):
            raise ValueError(f"Unexpected partial snapshot: {spec.name}")
        fresh = load_snapshot(part, (replace(spec, required=False),)).get(spec.name)
        if (fresh is None) != (
            status
            in {
                "unavailable",
                "deferred",
                "unchanged_upstream",
                "unchanged_http",
                "missing_api_key",
                "permission_not_confirmed",
                "missing_source_url",
                "missing_source_ids",
                "source_suspended",
            }
        ):
            raise ValueError(f"Collection report disagrees with data: {spec.name}")
        old = previous.get(spec.name)
        fresh_metrics = catalogue_stats(
            spec.importer, part / fresh["file"] if fresh is not None else None
        )
        old_metrics = catalogue_stats(
            spec.importer, directory / old["file"] if old is not None else None
        )
        warning = shrink_reason(old_metrics, fresh_metrics)
        reason = None
        if status in {
            "missing_api_key",
            "permission_not_confirmed",
            "missing_source_url",
            "missing_source_ids",
            "source_suspended",
        }:
            selected = old
            reason = status
        elif status == "unchanged_upstream":
            if (
                old is None
                or not supports(spec)
                or old.get("upstream_revision") != result[0].get("upstream_revision")
                or not old.get("upstream_revision")
                or old.get("parser_revision", 1) != parser_revision(spec.importer)
                or old["sha256"] != result[0].get("previous_sha256")
            ):
                raise ValueError(f"Unverified upstream reuse: {spec.name}")
            selected = old
            reason = "upstream_version_unchanged"
        elif status == "unchanged_http":
            if (
                old is None
                or not supports_http(spec)
                or old.get("url") != spec.url
                or old.get("parser_revision", 1) != parser_revision(spec.importer)
                or not validated(old.get("http_validator"))
                or old["http_validator"] != result[0].get("http_validator")
                or old["sha256"] != result[0].get("previous_sha256")
            ):
                raise ValueError(f"Unverified HTTP reuse: {spec.name}")
            selected = old
            reason = "http_not_modified"
        elif status == "deferred":
            if not previous_outcomes.get(spec.name, {}).get("last_attempted_at"):
                raise ValueError(
                    f"No previous attempt for deferred source: {spec.name}"
                )
            selected = old
            reason = "collection_interval"
        elif old is not None and (fresh is None or status == "bootstrap"):
            reason = "source_unavailable" if fresh is None else "bootstrap_fallback"
            selected = old
            status = "retained"
        elif warning and spec.importer not in allow_shrink:
            selected = old
            status = "retained"
            reason = warning
            logging.warning("Retaining %s: %s", spec.name, warning)
        elif old is not None and fresh is not None and old["sha256"] == fresh["sha256"]:
            selected = {
                **old,
                "parser_revision": fresh.get("parser_revision", 1),
                "upstream_revision": fresh.get("upstream_revision"),
            }
            if selected["upstream_revision"] is None:
                selected.pop("upstream_revision")
            selected.pop("http_validator", None)
            if fresh.get("http_validator"):
                selected["http_validator"] = fresh["http_validator"]
            status = "partial" if status == "partial" else "unchanged"
        elif fresh is not None:
            selected = {**fresh, "file": payload_filename(spec, fresh["sha256"])}
            copies.append((part / fresh["file"], directory / selected["file"]))
        else:
            selected = None
        if selected is None and spec.required:
            raise RuntimeError(f"Required source has no valid snapshot: {spec.name}")
        if selected is not None:
            entries.append(selected)
        metrics = old_metrics if selected is old else fresh_metrics
        outcomes.append(
            {
                **result[0],
                "status": status,
                "robots_permission_fingerprint": permission_fingerprint(spec.importer),
                **(
                    {
                        "details_permission_confirmed": os.environ.get(
                            "MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED"
                        )
                        == "1"
                    }
                    if spec.importer == "titles_animevost"
                    else {}
                ),
                "failure": (
                    previous_outcomes.get(spec.name, {}).get("failure")
                    if status == "deferred"
                    else result[0].get("failure")
                ),
                "attempted_parser_revision": (
                    previous_outcomes.get(spec.name, {}).get(
                        "attempted_parser_revision", 1
                    )
                    if status
                    in {
                        "deferred",
                        "missing_api_key",
                        "permission_not_confirmed",
                        "missing_source_url",
                        "missing_source_ids",
                        "source_suspended",
                    }
                    else parser_revision(spec.importer)
                ),
                "snapshot_parser_revision": selected.get("parser_revision", 1)
                if selected
                else None,
                "collection_mode": spec.collection_mode,
                "collection_interval_hours": spec.collection_interval_hours,
                "source_url": spec.url,
                "last_attempted_at": (
                    previous_outcomes.get(spec.name, {}).get("last_attempted_at")
                    if status
                    in {
                        "deferred",
                        "missing_api_key",
                        "permission_not_confirmed",
                        "missing_source_url",
                        "missing_source_ids",
                        "source_suspended",
                    }
                    else report["checked_at"]
                ),
                "last_success_at": (
                    report["checked_at"]
                    if status
                    in {"updated", "unchanged", "unchanged_upstream", "unchanged_http"}
                    else previous_outcomes.get(spec.name, {}).get(
                        "last_success_at",
                        old.get("downloaded_at") if old else None,
                    )
                ),
                "catalogue": metrics,
                "partial_snapshot": (
                    False
                    if status
                    in {"updated", "unchanged", "unchanged_upstream", "unchanged_http"}
                    else status == "partial"
                    or (
                        selected is old
                        and bool(
                            previous_outcomes.get(spec.name, {}).get("partial_snapshot")
                        )
                    )
                ),
                "attempted_catalogue": fresh_metrics,
                "retention_reason": reason,
                "upstream_download_skipped": status
                in {"unchanged_upstream", "unchanged_http"},
                "shrink_warning": warning,
                "bytes": (
                    (directory / selected["file"]).stat().st_size
                    if old is not None
                    and selected is not None
                    and selected["file"] == old["file"]
                    else (result[0]["bytes"] if selected is not None else 0)
                ),
            }
        )

    for source, target in copies:
        temp = target.with_suffix(".tmp")
        shutil.copyfile(source, temp)
        os.replace(temp, target)
    manifest = {
        "version": 1,
        "sources": sorted(entries, key=lambda item: item["name"]),
        "source_fingerprint": source_fingerprint(entries),
    }
    temp = directory / "manifest.tmp"
    temp.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(temp, directory / "manifest.json")
    active = {item["file"] for item in entries}
    for path in directory.glob("*.data"):
        if path.name not in active:
            path.unlink()
    load_snapshot(directory, specs)
    report = {"checked_at": _utc_now(), "sources": outcomes}
    (directory / "collection-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(
                "## Combined source collection\n\n"
                "| Source | Mode | Status | Bytes | Native IDs | With external ID |\n"
            )
            handle.write("| --- | --- | --- | ---: | ---: | ---: |\n")
            for item in outcomes:
                metrics = item["catalogue"] or {}
                handle.write(
                    f"| {item['source']} | {item['collection_mode']} | "
                    f"{item['status']} | {item['bytes']:,} | "
                    f"{metrics.get('native_ids', '—')} | "
                    f"{metrics.get('with_external_id', '—')} |\n"
                )
            for item in outcomes:
                if item["shrink_warning"]:
                    handle.write(f"\n- {item['source']}: {item['shrink_warning']}")
                    handle.write(f" ({item['status']})\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("matrix", "collect", "assemble"))
    parser.add_argument("--source")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--parts", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--defer", action="store_true")
    parser.add_argument("--check-upstream", action="store_true")
    parser.add_argument("--upstream-state", default="")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.command == "matrix":
        planned = matrix(SOURCE_SPECS, args.previous, force=args.force)
        print("matrix=" + json.dumps(planned, separators=(",", ":")))
    elif args.command == "collect":
        spec = next(
            (spec for spec in SOURCE_SPECS if source_key(spec) == args.source), None
        )
        if spec is None or args.directory is None:
            parser.error("collect requires a known --source and --directory")
        collect_one(
            args.directory,
            spec,
            deferred=args.defer,
            previous_directory=args.previous,
            check_upstream=args.check_upstream,
            upstream_state=json.loads(args.upstream_state)
            if args.upstream_state
            else None,
        )
    else:
        if args.directory is None or args.parts is None:
            parser.error("assemble requires --parts and --directory")
        allow_shrink = frozenset(
            item.strip()
            for item in os.environ.get("MAPPINGS_ALLOW_CATALOGUE_SHRINK", "").split(",")
            if item.strip()
        )
        known = {spec.importer for spec in SOURCE_SPECS}
        if allow_shrink - known:
            parser.error("Unknown importer in MAPPINGS_ALLOW_CATALOGUE_SHRINK")
        manifest = assemble(
            args.directory, args.parts, SOURCE_SPECS, allow_shrink=allow_shrink
        )
        print(manifest["source_fingerprint"])


if __name__ == "__main__":
    main()
