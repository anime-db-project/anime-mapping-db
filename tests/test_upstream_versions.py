from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.config import MappingSourceSpec, SOURCE_SPECS
from anime_mapping_db.pipeline.collection import (
    assemble,
    collect_one,
    matrix,
    source_key,
)
from anime_mapping_db.pipeline.collection_failures import CollectionFailure
from anime_mapping_db.pipeline.upstream_versions import (
    Revision,
    probe,
    supports,
    verify_file,
    verify_projected_bytes,
    verifying,
)


def git_blob(data):
    h = hashlib.sha1(usedforsecurity=False)
    h.update(f"blob {len(data)}\0".encode())
    h.update(data)
    return h.hexdigest()


RAW = MappingSourceSpec(
    "fixture",
    "https://raw.githubusercontent.com/owner/repo/main/data/dump.json",
    "fribb",
    True,
    "fixture",
)
ASSET = MappingSourceSpec(
    "release",
    "https://github.com/owner/repo/releases/latest/download/dump.json",
    "fribb",
    True,
    "fixture",
    checksum_url="https://github.com/owner/repo/releases/latest/download/dump.json.sha256",
)
PAYLOAD = b'[{"mal_id": 1, "anilist_id": 2}]'


def revision(data, token="a" * 64, projected=False):
    return Revision(token, "git-blob", git_blob(data), projected)


class UpstreamVersionTests(unittest.TestCase):
    def test_exact_blob_tree_not_repository_head_or_contents(self):
        requests = []

        def handler(req):
            requests.append(req.url.path)
            if req.url.path.endswith("/main"):
                return httpx.Response(
                    200,
                    json={
                        "sha": "1" * 40,
                        "truncated": False,
                        "tree": [
                            {"path": "data", "type": "tree", "sha": "2" * 40},
                            {"path": "README.md", "type": "blob", "sha": "3" * 40},
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "sha": "2" * 40,
                    "truncated": False,
                    "tree": [
                        {
                            "path": "dump.json",
                            "type": "blob",
                            "mode": "100644",
                            "sha": git_blob(PAYLOAD),
                            "size": len(PAYLOAD),
                        }
                    ],
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rev = probe(RAW, client)
        self.assertEqual(rev.digest, git_blob(PAYLOAD))
        self.assertEqual(
            requests,
            [
                "/repos/owner/repo/git/trees/main",
                "/repos/owner/repo/git/trees/" + "2" * 40,
            ],
        )

    def test_release_asset_digest_and_checksum_change_token(self):
        release = {
            "id": 123,
            "tag_name": "v1",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": "dump.json",
                    "state": "uploaded",
                    "id": 11,
                    "size": len(PAYLOAD),
                    "digest": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest(),
                    "updated_at": "2026-01-01",
                },
                {
                    "name": "dump.json.sha256",
                    "state": "uploaded",
                    "id": 12,
                    "size": 64,
                    "digest": "sha256:" + "b" * 64,
                    "updated_at": "2026-01-01",
                },
            ],
        }
        with httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=release))
        ) as client:
            old = probe(ASSET, client)
            release["assets"][1]["id"] = 13
            new = probe(ASSET, client)
            self.assertNotEqual(old.token, new.token)
            release["assets"][0].pop("digest")
            self.assertIsNone(probe(ASSET, client))

    def test_fixed_tag_and_symlink_not_reused(self):
        fixed = MappingSourceSpec(
            "fixed",
            "https://github.com/owner/repo/releases/download/v3/file.json",
            "fribb",
            True,
            "fixture",
        )

        def route(req):
            self.assertTrue(req.url.path.endswith("/releases/tags/v3"))
            return httpx.Response(200, json={"tag_name": "v4", "assets": []})

        with httpx.Client(transport=httpx.MockTransport(route)) as client:
            self.assertIsNone(probe(fixed, client))
        direct = MappingSourceSpec(
            "raw",
            "https://raw.githubusercontent.com/owner/repo/main/file.json",
            "fribb",
            True,
            "fixture",
        )
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    json={
                        "truncated": False,
                        "tree": [
                            {
                                "path": "file.json",
                                "type": "blob",
                                "mode": "120000",
                                "sha": "1" * 40,
                            }
                        ],
                    },
                )
            )
        ) as client:
            self.assertIsNone(probe(direct, client))

    def test_first_download_then_metadata_only_then_changed_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshots = root / "snapshots"
            parts = root / "parts"
            part = parts / f"mapping-source-{source_key(RAW)}"

            def download(_spec, target):
                target.write_bytes(PAYLOAD)

            oldrev = revision(PAYLOAD)
            with (
                patch(
                    "anime_mapping_db.pipeline.collection.discover", return_value=oldrev
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=download,
                ),
                patch("anime_mapping_db.pipeline.snapshots._validate_payload"),
            ):
                collect_one(part, RAW, check_upstream=True)
            before = assemble(snapshots, parts, (RAW,))
            self.assertEqual(before["sources"][0]["upstream_revision"], oldrev.token)
            state = json.loads(
                matrix((RAW,), snapshots)["include"][0]["upstream_state"]
            )
            self.assertEqual(state["revision"], oldrev.token)
            self.assertEqual(
                matrix((RAW,), snapshots, force=True)["include"][0]["upstream_state"],
                "",
            )
            shutil.rmtree(part)
            with (
                patch(
                    "anime_mapping_db.pipeline.collection.discover", return_value=oldrev
                ),
                patch("anime_mapping_db.pipeline.snapshots._download") as fetch,
            ):
                collect_one(part, RAW, check_upstream=True, upstream_state=state)
                fetch.assert_not_called()
            self.assertEqual(list(part.glob("*.data")), [])
            after = assemble(snapshots, parts, (RAW,))
            self.assertEqual(after, before)
            outcome = json.loads((snapshots / "collection-report.json").read_text())[
                "sources"
            ][0]
            self.assertEqual(outcome["status"], "unchanged_upstream")
            self.assertEqual(outcome["last_success_at"], outcome["last_attempted_at"])
            self.assertEqual(outcome["retention_reason"], "upstream_version_unchanged")
            shutil.rmtree(part)
            new_payload = PAYLOAD + b"\n"
            newrev = revision(new_payload, "b" * 64)
            with (
                patch(
                    "anime_mapping_db.pipeline.collection.discover", return_value=newrev
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=lambda spec, target: target.write_bytes(new_payload),
                ),
                patch("anime_mapping_db.pipeline.snapshots._validate_payload"),
            ):
                collect_one(part, RAW, check_upstream=True, upstream_state=state)
            after = assemble(snapshots, parts, (RAW,))
            self.assertNotEqual(
                after["source_fingerprint"], before["source_fingerprint"]
            )
            self.assertEqual(after["sources"][0]["upstream_revision"], newrev.token)

    def test_metadata_unavailable_does_not_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch(
                    "anime_mapping_db.pipeline.collection.discover", return_value=None
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=lambda spec, target: target.write_bytes(PAYLOAD),
                ) as fetch,
                patch("anime_mapping_db.pipeline.snapshots._validate_payload"),
            ):
                result = collect_one(
                    Path(tmp),
                    RAW,
                    check_upstream=True,
                    upstream_state={"revision": "a" * 64, "sha256": "b" * 64},
                )
            fetch.assert_called_once()
            self.assertNotIn("upstream_revision", result["sources"][0])

    def test_mismatch_and_projected_input_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "data"
            target.write_bytes(b"stale")
            with self.assertRaisesRegex(CollectionFailure, "upstream_revision_changed"):
                verify_file(target, revision(PAYLOAD))
            with verifying(revision(PAYLOAD, projected=True)):
                verify_projected_bytes(PAYLOAD)
                with self.assertRaisesRegex(
                    CollectionFailure, "upstream_revision_changed"
                ):
                    verify_projected_bytes(b"stale")
            with (
                patch(
                    "anime_mapping_db.pipeline.collection.discover",
                    return_value=revision(PAYLOAD),
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=lambda spec, target: target.write_bytes(b"stale"),
                ),
            ):
                manifest = collect_one(root / "part", RAW, check_upstream=True)
            self.assertFalse(manifest["sources"])
            report = json.loads((root / "part" / "collection-report.json").read_text())
            self.assertEqual(
                report["sources"][0]["failure"]["reason"], "upstream_revision_changed"
            )

    def test_skip_requires_verified_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parts = root / "parts"
            part = parts / f"mapping-source-{source_key(RAW)}"
            with patch(
                "anime_mapping_db.pipeline.collection.discover",
                return_value=revision(PAYLOAD),
            ):
                collect_one(
                    part,
                    RAW,
                    check_upstream=True,
                    upstream_state={"revision": "a" * 64, "sha256": "b" * 64},
                )
            with self.assertRaisesRegex(ValueError, "Unverified upstream reuse"):
                assemble(root / "snapshots", parts, (RAW,))

    def test_all_supported_configured_dumps_have_expected_modes(self):
        sources = [s for s in SOURCE_SPECS if supports(s)]
        self.assertGreaterEqual(len(sources), 15)
        self.assertIn("titles_bangumi", {s.importer for s in sources})
        self.assertTrue(
            all(
                s.collection_mode == "single"
                or s.importer in {"titles_bangumi", "titles_soruly_chinese"}
                for s in sources
            )
        )
