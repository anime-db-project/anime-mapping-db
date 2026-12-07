from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.pipeline.collection import (
    _due,
    collect_one,
    assemble,
    matrix,
    source_key,
)
from anime_mapping_db.pipeline.parser_versions import parser_revision
from anime_mapping_db.pipeline.upstream_versions import Revision
from anime_mapping_db.pipeline.snapshots import collect

import hashlib


class ParserRevisionTests(unittest.TestCase):
    def test_revision_invalidates_interval_but_not_access_backoff(self):
        spec = MappingSourceSpec(
            "AniZone",
            "https://example.invalid",
            "titles_anizone",
            False,
            "fixture",
            collection_interval_hours=168,
        )
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        old = {
            "status": "deferred",
            "last_attempted_at": "2026-12-07T12:00:00+00:00",
            "attempted_parser_revision": 1,
        }
        self.assertTrue(_due(spec, old, now))
        old["failure"] = {"reason": "robots_denied"}
        self.assertFalse(_due(spec, old, now))
        old.pop("failure")
        old["attempted_parser_revision"] = parser_revision(spec.importer)
        self.assertFalse(_due(spec, old, now))
        old["partial_snapshot"] = True
        old["last_attempted_at"] = "2026-12-06T12:00:00+00:00"
        self.assertTrue(_due(spec, old, now))

    def test_changed_parser_cannot_reuse_old_upstream_token(self):
        spec = MappingSourceSpec(
            "fixture",
            "https://raw.githubusercontent.com/a/b/main/file.json",
            "fribb",
            False,
            "fixture",
        )
        payload = b'[{"mal_id": 1}]'
        digest = hashlib.sha1(
            b"blob " + str(len(payload)).encode() + b"\0" + payload,
            usedforsecurity=False,
        ).hexdigest()
        rev = Revision("a" * 64, "git-blob", digest)

        def download(spec, target):
            target.write_bytes(payload)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshots = root / "snapshots"
            parts = root / "parts"
            part = parts / f"mapping-source-{source_key(spec)}"
            with (
                patch(
                    "anime_mapping_db.pipeline.collection.discover", return_value=rev
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=download,
                ),
                patch("anime_mapping_db.pipeline.snapshots._validate_payload"),
            ):
                collect_one(part, spec, check_upstream=True)
                first = assemble(snapshots, parts, (spec,))
                state = json.loads(
                    matrix((spec,), snapshots)["include"][0]["upstream_state"]
                )
                with (
                    patch(
                        "anime_mapping_db.pipeline.collection.parser_revision",
                        return_value=2,
                    ),
                    patch(
                        "anime_mapping_db.pipeline.snapshots.parser_revision",
                        return_value=2,
                    ),
                    patch(
                        "anime_mapping_db.pipeline.snapshots._download",
                        side_effect=download,
                    ) as fetch,
                ):
                    collect_one(part, spec, check_upstream=True, upstream_state=state)
                    fetch.assert_called_once()
                    second = assemble(snapshots, parts, (spec,))
                self.assertEqual(second["sources"][0]["parser_revision"], 2)
                self.assertEqual(
                    second["source_fingerprint"], first["source_fingerprint"]
                )

    def test_same_bytes_without_verified_metadata_drops_stale_token(self):
        spec = MappingSourceSpec(
            "fixture",
            "https://raw.githubusercontent.com/a/b/main/file.json",
            "fribb",
            False,
            "fixture",
        )
        payload = b'[{"mal_id": 1}]'
        digest = hashlib.sha1(
            b"blob " + str(len(payload)).encode() + b"\0" + payload,
            usedforsecurity=False,
        ).hexdigest()
        rev = Revision("a" * 64, "git-blob", digest)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=lambda spec, target: target.write_bytes(payload),
                ),
                patch("anime_mapping_db.pipeline.snapshots._validate_payload"),
            ):
                first = collect(root, (spec,), upstream_revision=rev)
                second = collect(root, (spec,))
            self.assertEqual(first["sources"][0]["upstream_revision"], rev.token)
            self.assertNotIn("upstream_revision", second["sources"][0])

    def test_incremental_snapshot_registry_restores_anixart_and_animevost(self):
        from anime_mapping_db.pipeline.collection_policy import uses_previous_snapshot

        for importer in ("titles_anixart", "titles_animevost"):
            with self.subTest(importer=importer), TemporaryDirectory() as tmp:
                root = Path(tmp)
                prior = root / "previous"
                target = root / "part"
                spec = MappingSourceSpec(
                    importer,
                    "https://example.invalid",
                    importer,
                    False,
                    "fixture",
                    supplemental=True,
                )

                def download(spec, target, **kwargs):
                    target.write_text(json.dumps([{"id": "7", "title_names": []}]))

                with patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=download,
                ):
                    previous = collect(prior, (spec,))
                self.assertTrue(uses_previous_snapshot(importer))
                self.assertTrue(
                    matrix((spec,), prior)["include"][0]["restore_previous"]
                )
                with patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=download,
                ) as fetch:
                    collect(target, (spec,), previous_directory=prior)
                    self.assertEqual(
                        fetch.call_args.kwargs["previous_path"],
                        prior / previous["sources"][0]["file"],
                    )
