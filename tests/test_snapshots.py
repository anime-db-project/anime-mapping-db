from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingRecord
from anime_mapping_db.pipeline.snapshots import collect, compare, load_snapshot
from anime_mapping_db.pipeline.updater import update_mapping_database
from anime_mapping_db.storage.distribution import STORAGE_PROFILE
from anime_mapping_db.config.title_languages import TITLE_LANGUAGE_PROFILE


class SnapshotTests(unittest.TestCase):
    def test_offline_build_and_unchanged_collection(self) -> None:
        spec = MappingSourceSpec(
            "base", "https://example.invalid/base.json", "base", True, "test"
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshots = root / "snapshots"

            def download(_spec, target):
                target.write_text('[{"id":1}]', encoding="utf-8")
                return "unused"

            def importer(_path):
                yield MappingRecord("1", {"mal": ("1",), "anilist": ("2",)}, "test", 95)

            with (
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=download,
                ),
                patch("anime_mapping_db.importers.IMPORTERS", {"base": importer}),
            ):
                first = collect(snapshots, (spec,))
                second = collect(snapshots, (spec,))
            self.assertEqual(first, second)
            with (
                patch("anime_mapping_db.pipeline.snapshots.SOURCE_SPECS", (spec,)),
                patch("anime_mapping_db.pipeline.updater.SOURCE_SPECS", (spec,)),
                patch(
                    "anime_mapping_db.pipeline.updater.IMPORTERS", {"base": importer}
                ),
                patch(
                    "anime_mapping_db.pipeline.updater.mappings_db_path",
                    return_value=root / "runtime.db",
                ),
                patch(
                    "anime_mapping_db.pipeline.updater.mappings_evidence_db_path",
                    return_value=root / "evidence.db",
                ),
                patch(
                    "anime_mapping_db.pipeline.updater._download",
                    side_effect=AssertionError("network"),
                ),
            ):
                self.assertFalse(compare(snapshots, first))
                self.assertTrue(compare(snapshots, first, force=True))
                previous = {
                    **first,
                    "release_tag": "v1",
                    "storage": {"profile": "compact-v1"},
                }
                self.assertTrue(compare(snapshots, previous))
                previous["storage"]["profile"] = STORAGE_PROFILE
                self.assertTrue(compare(snapshots, previous))
                previous["storage"]["title_language_profile"] = TITLE_LANGUAGE_PROFILE
                self.assertFalse(compare(snapshots, previous))
                self.assertIsNotNone(update_mapping_database(snapshot_dir=snapshots))
            with patch(
                "anime_mapping_db.pipeline.snapshots._download",
                side_effect=RuntimeError("offline"),
            ):
                self.assertEqual(collect(snapshots, (spec,)), first)
            entry = load_snapshot(snapshots, (spec,))[spec.name]
            (snapshots / entry["file"]).write_text("corrupt", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_snapshot(snapshots, (spec,))
