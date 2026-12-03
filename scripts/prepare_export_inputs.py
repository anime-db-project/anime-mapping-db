"""Verify release input checksums before decompressing optional exports."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import zstandard


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(root, tag):
    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest["release_tag"] != tag or not manifest.get("build_id"):
        raise RuntimeError("Export requires a verified release generation")
    for name in ("LICENSE", "DATA_LICENSE.md", "THIRD_PARTY_NOTICES.md"):
        item = manifest["assets"][name.removesuffix(".md").lower()]
        src = root / name
        if (
            item["name"] != name
            or src.stat().st_size != item["size"]
            or digest(src) != item["sha256"]
        ):
            raise RuntimeError(f"License asset verification failed: {name}")
    for key, name in (
        ("runtime_zstd", "mappings.db.zst"),
        ("evidence_zstd", "mappings-evidence.db.zst"),
    ):
        item = manifest["assets"][key]
        src = root / name
        if (
            item["name"] != name
            or src.stat().st_size != item["size"]
            or digest(src) != item["sha256"]
        ):
            raise RuntimeError(f"Release asset verification failed: {name}")
        dst = src.with_suffix("")
        if dst.exists():
            raise ValueError(f"Output already exists: {dst}")
        with src.open("rb") as inp, dst.open("wb") as out:
            zstandard.ZstdDecompressor().copy_stream(inp, out)
    if digest(root / "mappings.db") != manifest["assets"]["runtime"]["sha256"]:
        raise RuntimeError("Decompressed runtime checksum differs")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), sys.argv[2])
