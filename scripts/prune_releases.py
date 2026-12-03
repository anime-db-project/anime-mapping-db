"""Keep the newest published mapping data releases, never delete Git tags."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

REPOSITORY = "anime-db-project/anime-mapping-db"
KEEP = 10
TAG = re.compile(r"v\d{4}\.\d{2}\.\d{2}\.(?:\d+|collection-\d+)\Z")
REQUIRED_ASSETS = {
    "mappings.db",
    "mappings.db.zst",
    "mappings-evidence.db.zst",
    "mappings.tsv.zst",
    "mappings.jsonl.zst",
    "manifest.json",
    "SHA256SUMS",
    "performance.json",
    "statistics.json",
}


def eligible(release):
    return (
        not release["draft"]
        and not release["prerelease"]
        and bool(release["published_at"])
        and bool(TAG.fullmatch(release["tag_name"]))
    )


def plan(releases, latest_id, *, keep=KEEP):
    if keep < 1:
        raise ValueError("Keep at least one release")
    if len({r["id"] for r in releases}) != len(releases):
        raise RuntimeError("Duplicate release IDs in listing")
    ordered = sorted(
        (r for r in releases if eligible(r)),
        key=lambda r: (
            datetime.fromisoformat(r["published_at"].replace("Z", "+00:00")),
            r["id"],
        ),
        reverse=True,
    )
    retained = ordered[:keep]
    latest = next((r for r in ordered if r["id"] == latest_id), None)
    if latest and latest not in retained:
        retained[-1] = latest
    retain_ids = {r["id"] for r in retained}
    return retained, [r for r in ordered if r["id"] not in retain_ids]


def require_complete(release):
    if not eligible(release):
        raise RuntimeError(
            "Safety check: protected release is not a published mapping release"
        )
    assets = {
        a["name"]: a
        for a in release["assets"]
        if a.get("state") == "uploaded" and a.get("size", 0) > 0
    }
    missing = REQUIRED_ASSETS - assets.keys()
    if missing:
        raise RuntimeError(
            f"Safety check: {release['tag_name']} missing uploaded assets {sorted(missing)}"
        )


def verify_manifest(release, manifest):
    if manifest["release_tag"] != release["tag_name"]:
        raise RuntimeError("Published tag differs from verified manifest")
    assets = {a["name"]: a for a in release["assets"]}
    if manifest.get("modules"):
        mandatory = {"LICENSE", "DATA_LICENSE.md", "THIRD_PARTY_NOTICES.md"} | {
            f"mappings-{name}.db.zst"
            for name in (
                "core",
                "registry",
                "names",
                "urls",
                "catalogues",
                "provenance",
            )
        }
        declared = {item["name"] for item in manifest["assets"].values()}
        if missing := mandatory - declared:
            raise RuntimeError(
                f"Modular manifest omits required assets: {sorted(missing)}"
            )
    for item in manifest["assets"].values():
        actual = assets.get(item["name"])
        if (
            not actual
            or actual.get("state") != "uploaded"
            or actual["size"] != item["size"]
        ):
            raise RuntimeError(f"Published asset differs from manifest: {item['name']}")
        if actual.get("digest") and actual["digest"] != "sha256:" + item["sha256"]:
            raise RuntimeError(
                f"Published checksum differs from manifest: {item['name']}"
            )


def download_manifest(repo, tag):
    return json.loads(
        subprocess.check_output(
            [
                "gh",
                "release",
                "download",
                tag,
                "--repo",
                repo,
                "--pattern",
                "manifest.json",
                "--output",
                "-",
            ],
            text=True,
        )
    )


def api(*args):
    return subprocess.check_output(["gh", "api", *args], text=True)


def list_releases(repo):
    pages = json.loads(
        api("--paginate", "--slurp", f"repos/{repo}/releases?per_page=100")
    )
    return [release for page in pages for release in page]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=REPOSITORY, choices=[REPOSITORY])
    parser.add_argument(
        "--apply", action="store_true", help="Actually delete old releases"
    )
    parser.add_argument(
        "--published-tag",
        help="Require newly published release to be complete and retained",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Verify freshly uploaded asset sizes against local manifest",
    )
    args = parser.parse_args()
    releases = list_releases(args.repo)
    if not releases:
        print("No releases to clean")
        return
    latest = json.loads(api(f"repos/{args.repo}/releases/latest"))
    require_complete(latest)
    verify_manifest(latest, download_manifest(args.repo, latest["tag_name"]))
    kept, deleted = plan(releases, latest["id"])
    if args.published_tag:
        published = next((r for r in kept if r["tag_name"] == args.published_tag), None)
        if published is None:
            raise RuntimeError(
                "Safety check: newly published release would not be retained"
            )
        require_complete(published)
        if args.manifest:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
            verify_manifest(published, manifest)

    total = sum(a["size"] for r in deleted for a in r["assets"])
    print(
        f"Keep {len(kept)} mapping releases: " + ", ".join(r["tag_name"] for r in kept)
    )
    print(
        f"{'Delete' if args.apply else 'Would delete'} {len(deleted)} releases ({total} asset bytes); Git tags are preserved."
    )
    for r in deleted:
        print(r["tag_name"], r["id"])
    if not args.apply:
        return
    # Refresh the protected latest ID immediately before deletion. Workflows
    # share the publisher concurrency group, so two pruners cannot overlap.
    if json.loads(api(f"repos/{args.repo}/releases/latest"))["id"] != latest["id"]:
        raise RuntimeError("Latest release changed during cleanup; retry")
    for r in reversed(deleted):
        api("--method", "DELETE", f"repos/{args.repo}/releases/{int(r['id'])}")
        print(f"Deleted release {r['tag_name']} (tag retained)", flush=True)


if __name__ == "__main__":
    main()
