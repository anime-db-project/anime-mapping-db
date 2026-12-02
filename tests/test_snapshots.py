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
from anime_mapping_db.title_urls import TITLE_URL_PROFILE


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
                self.assertTrue(compare(snapshots, previous))
                previous["storage"]["title_url_profile"] = TITLE_URL_PROFILE
                self.assertTrue(compare(snapshots, previous))
                from anime_mapping_db.scoped_links import SCOPED_LINK_PROFILE

                previous["storage"]["scoped_link_profile"] = SCOPED_LINK_PROFILE
                self.assertTrue(compare(snapshots, previous))
                from anime_mapping_db.ambiguity import AMBIGUITY_PROFILE

                previous["storage"]["ambiguity_profile"] = AMBIGUITY_PROFILE
                from anime_mapping_db.pipeline.release import BUILD_SEMANTICS_PROFILE

                previous["storage"]["build_semantics_profile"] = BUILD_SEMANTICS_PROFILE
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

    def test_ambiguity_evidence_offline_pipeline(self):
        from anime_mapping_db.ambiguity import AmbiguityResolver
        from anime_mapping_db.importers.direct import import_anibridge

        spec = MappingSourceSpec(
            "anibridge/anibridge-mappings",
            "https://example.invalid/bridge.json",
            "anibridge",
            True,
            "fixture",
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshots = root / "snapshots"
            db = root / "runtime.db"

            def download(_spec, target):
                target.write_text(
                    '{"tvdb_show:100:s1":{"mal:10":{"1-12":"1-12"}},'
                    '"tvdb_show:100:s2":{"mal:11":{"1-12":"1-12"}}}',
                    encoding="utf-8",
                )
                return "unused"

            importers = {"anibridge": import_anibridge}
            with (
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=download,
                ),
                patch("anime_mapping_db.importers.IMPORTERS", importers),
            ):
                collect(snapshots, (spec,))
            with (
                patch("anime_mapping_db.pipeline.snapshots.SOURCE_SPECS", (spec,)),
                patch("anime_mapping_db.pipeline.updater.SOURCE_SPECS", (spec,)),
                patch("anime_mapping_db.pipeline.updater.IMPORTERS", importers),
                patch(
                    "anime_mapping_db.pipeline.updater.mappings_db_path",
                    return_value=db,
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
                self.assertIsNotNone(update_mapping_database(snapshot_dir=snapshots))
            routes = AmbiguityResolver(db).routes_for("tvdb", "100")
            self.assertEqual(len(routes), 1)
            self.assertEqual(routes[0]["category"], "series_scope")
            self.assertEqual(routes[0]["covered_candidates"], 2)

    def test_wikidata_legacy_snapshot_retained(self):
        from dataclasses import replace
        from anime_mapping_db.config import SOURCE_SPECS
        from anime_mapping_db.config.sources import _WIKIDATA_MULTI_LEGACY_URL

        spec = next(s for s in SOURCE_SPECS if s.importer == "wikidata_multi")
        legacy = replace(spec, url=_WIKIDATA_MULTI_LEGACY_URL)
        with tempfile.TemporaryDirectory() as temporary:
            snapshots = Path(temporary)

            def download(_spec, target):
                target.write_text(
                    '{"results":{"bindings":[{"item":{"value":"http://www.wikidata.org/entity/Q1"},"prop":{"value":"http://www.wikidata.org/prop/direct/P4086"},"id":{"value":"1"}}]}}',
                    encoding="utf-8",
                )
                return "unused"

            with patch(
                "anime_mapping_db.pipeline.snapshots._download", side_effect=download
            ):
                old = collect(snapshots, (legacy,))
            self.assertEqual(
                load_snapshot(snapshots, (spec,))[spec.name]["url"], legacy.url
            )
            with patch(
                "anime_mapping_db.pipeline.snapshots._download",
                side_effect=RuntimeError("offline"),
            ):
                self.assertEqual(collect(snapshots, (spec,)), old)
            with self.assertRaises(ValueError):
                load_snapshot(
                    snapshots, (replace(spec, url="https://example.invalid"),)
                )
