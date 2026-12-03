from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from anime_mapping_db.ambiguity import DATASETS, build_ambiguity_index
from anime_mapping_db.anchors import AnchorResolver, materialize_anchor_index
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.importers.common import values
from anime_mapping_db.importers.direct import _ids_from_source_urls
from anime_mapping_db.pipeline.release import package_release
from anime_mapping_db.resolver import set_mapping_override
from anime_mapping_db.storage.publication import (
    acquire_lock,
    build_id,
    publish_pair,
    recover_pair,
    writer_lock,
)


class AuditReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def build(self, prefix, records=None):
        db, ev = self.root / (prefix + ".db"), self.root / (prefix + "-evidence.db")
        with MappingDatabaseBuilder(db, evidence_path=ev) as b:
            b.ingest_dataset(
                MappingSourceSpec(
                    "fixture", "https://example.invalid", "test", True, "fixture"
                ),
                records
                if records is not None
                else [
                    MappingRecord(
                        "1", {"mal": ("1",), "anilist": ("10",)}, "fixture", 95
                    ),
                    MappingRecord(
                        "2", {"mal": ("2",), "anilist": ("20",)}, "fixture", 95
                    ),
                ],
                sha256="fixture",
                downloaded_at="2026-01-01",
            )
            b.finalize(built_at="2026-01-01")
        return db, ev

    def test_partition_changes_without_node_count_change(self):
        db, _ = self.build("one")
        materialize_anchor_index(db)
        r = AnchorResolver(db)
        unaffected = r.anchor_for({"mal": "2"}).anchor_id
        old = r.anchor_for({"mal": "1"}).anchor_id
        with closing(sqlite3.connect(db)) as c:
            c.execute("UPDATE edges SET status='candidate' WHERE a_node=1 AND b_node=2")
            c.commit()
        self.assertEqual(materialize_anchor_index(db).entities, 3)
        self.assertEqual(r.anchor_for({"mal": "2"}).anchor_id, unaffected)
        self.assertIn(
            old,
            {
                r.anchor_for({"mal": "1"}).anchor_id,
                r.anchor_for({"anilist": "10"}).anchor_id,
            },
        )
        self.assertNotEqual(
            r.anchor_for({"mal": "1"}).anchor_id,
            r.anchor_for({"anilist": "10"}).anchor_id,
        )
        self.assertEqual(materialize_anchor_index(db).reused, 3)

    def test_anchor_highwater_and_split_history(self):
        old, _ = self.build("one")
        materialize_anchor_index(old)
        r = AnchorResolver(old)
        previous = r.anchor_for({"mal": "1"}).anchor_id
        high = max(
            r.anchor_for({"mal": "1"}).anchor_id, r.anchor_for({"mal": "2"}).anchor_id
        )
        with closing(sqlite3.connect(old)) as c:
            c.execute("UPDATE edges SET status='candidate' WHERE a_node=1 AND b_node=2")
            c.commit()
        materialize_anchor_index(old)
        lineage = r.lineage_for(previous)
        self.assertEqual(len([x for x in lineage if x["kind"] == "split"]), 1)
        self.assertGreater(
            max(
                r.anchor_for({"mal": "1"}).anchor_id,
                r.anchor_for({"anilist": "10"}).anchor_id,
            ),
            high,
        )
        prior_lineage = r.lineage_for(previous)
        materialize_anchor_index(old, force=True)
        self.assertEqual(r.lineage_for(previous), prior_lineage)

    def test_ambiguity_failure_preserves_previous_index(self):
        db, _ = self.build(
            "one",
            [
                MappingRecord(
                    "1", {"mal": ("1",), "anilist": ("10", "11")}, "fixture", 95
                )
            ],
        )
        p = self.root / "bridge.json"
        p.write_text(
            json.dumps({"mal:1": {"anilist:10": {"1": "1"}, "anilist:11": {"2": "1"}}})
        )
        name = next(iter(DATASETS))
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        with closing(sqlite3.connect(db)) as c:
            c.execute("PRAGMA foreign_keys=ON")
            build_ambiguity_index(c, {name: (p, sha)}, {name: sha})
            before = c.execute("SELECT * FROM ambiguity_scope_claims").fetchall()
            self.assertTrue(before)
            with self.assertRaises(ValueError):
                build_ambiguity_index(c, {name: (p, "wrong")}, {name: sha})
            self.assertEqual(
                before, c.execute("SELECT * FROM ambiguity_scope_claims").fetchall()
            )
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_duplicate_count_and_collision(self):
        record = MappingRecord(
            "same", {"mal": ("1",), "anilist": ("10",)}, "fixture", 95
        )
        db, ev = self.build("one", [record, record])
        with closing(sqlite3.connect(ev)) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM records").fetchone()[0], 1)
            self.assertEqual(
                c.execute("SELECT SUM(record_count) FROM datasets").fetchone()[0], 1
            )
        with self.assertRaisesRegex(ValueError, "Conflicting duplicate"):
            self.build(
                "two",
                [
                    record,
                    MappingRecord(
                        "same", {"mal": ("1",), "anilist": ("11",)}, "fixture", 95
                    ),
                ],
            )

    def test_pair_identity_and_rollback(self):
        db, ev = self.build("one")
        new, new_ev = self.build("two")
        first = build_id(db)
        second = build_id(new)
        self.assertNotEqual(first, second)
        with self.assertRaisesRegex(RuntimeError, "build IDs"):
            package_release(db, new_ev, self.root / "release", release_tag="vfixture")
        original = os.replace

        def fail_second(src, dst):
            if src == new_ev:
                raise OSError("injected evidence replace failure")
            return original(src, dst)

        with writer_lock(db):
            with patch(
                "anime_mapping_db.storage.publication.os.replace",
                side_effect=fail_second,
            ):
                with self.assertRaisesRegex(OSError, "injected"):
                    publish_pair(db, ev, new, new_ev)
            self.assertEqual(build_id(db), first)
            self.assertEqual(build_id(ev), first)
            recover_pair(db, ev)
        self.assertFalse(db.with_suffix(".db.publish.json").exists())

    def test_live_lock_never_reclaimed_by_age_and_blocks_override(self):
        db, _ = self.build("one")
        lock = db.with_suffix(".db.lock")
        with writer_lock(db):
            os.utime(lock, (1, 1))
            self.assertIsNone(acquire_lock(lock))
            with self.assertRaisesRegex(RuntimeError, "writer busy"):
                set_mapping_override(
                    "mal",
                    "1",
                    "anilist",
                    "10",
                    action="reject",
                    reason="fixture",
                    path=db,
                )
        set_mapping_override(
            "mal", "1", "anilist", "10", action="reject", reason="fixture", path=db
        )

    def test_optional_profiles_and_batch(self):
        import zstandard as zstd
        from anime_mapping_db import MappingResolver
        from anime_mapping_db.storage.profiles import package_profiles

        db, ev = self.build("one")
        materialize_anchor_index(db)
        from anime_mapping_db.identifier_types import create_identifier_tables

        for path in (db, ev):
            with closing(sqlite3.connect(path)) as conn:
                create_identifier_tables(conn)
        out = self.root / "release"
        package_release(db, ev, out, release_tag="vfixture")
        compact = self.root / "compact-evidence.db"
        with (
            (out / "mappings-evidence.db.zst").open("rb") as src,
            compact.open("wb") as dst,
        ):
            zstd.ZstdDecompressor().copy_stream(src, dst)
        profiles = self.root / "profiles"
        result = package_profiles(out / "mappings.db", compact, profiles)
        self.assertEqual(len(result["assets"]), 1)
        self.assertTrue(result["evidence_already_paired"])
        r = MappingResolver(out / "mappings.db")
        core = MappingResolver(profiles / "mappings-core.db")
        sample = [{"mal": "1"}, {"mal": "2"}, {"mal": "unknown"}, {}]
        self.assertEqual(core.resolve_many(sample), [r.resolve(x) for x in sample])
        self.assertEqual(
            AnchorResolver(db).anchor_for({"mal": "1"}),
            AnchorResolver(profiles / "mappings-core.db").anchor_for({"mal": "1"}),
        )
        from anime_mapping_db import open_evidence

        with open_evidence(compact, out / "mappings.db") as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM edge_evidence").fetchone()[0], 2
            )

    def test_importers_reject_spoofed_urls_and_unicode_numeric(self):
        self.assertEqual(
            _ids_from_source_urls(
                [
                    "https://evil.invalid/myanimelist.net/anime/123",
                    "https://example.org/path?next=https://myanimelist.net/anime/456",
                    "https://myanimelist.net/anime/12/episode/3",
                    "https://myanimelist.net/anime/7",
                ]
            ),
            {"mal": ("7",)},
        )
        self.assertEqual(values(["²", "١٢", "１２", "12"], numeric=True), ("12",))
