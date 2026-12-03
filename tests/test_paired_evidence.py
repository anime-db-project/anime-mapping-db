from __future__ import annotations

import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db import open_evidence
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.storage.paired_evidence import create_paired_evidence
from anime_mapping_db.storage.distribution import compact_runtime_database
from anime_mapping_db.title_names import create_title_names


class PairedEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.staging = self.root / "stage.db"
        self.evidence = self.root / "stage-evidence.db"
        self.runtime = self.root / "mappings.db"
        self.pair = self.root / "mappings-evidence.db"
        with MappingDatabaseBuilder(self.staging, evidence_path=self.evidence) as b:
            b.ingest_dataset(
                MappingSourceSpec(
                    "fixture", "https://example.invalid", "test", True, "fixture"
                ),
                [
                    MappingRecord(
                        "1", {"mal": ("1",), "anilist": ("10",)}, "fixture", 95
                    )
                ],
                sha256="fixture",
                downloaded_at="2026-01-01",
            )
            b.finalize(built_at="2026-01-01")
            create_title_names(b.conn)
            b.conn.execute(
                "INSERT INTO title_names VALUES('mal','1','en','primary','Example','example','fixture','title')"
            )
            b.conn.commit()
        compact_runtime_database(self.staging, self.runtime)

    def test_exact_pair_no_nodes_or_duplicate_catalogue(self):
        create_paired_evidence(self.evidence, self.runtime, self.pair)
        with closing(sqlite3.connect(self.pair)) as c:
            self.assertEqual(
                {
                    name
                    for (name,) in c.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    )
                },
                {
                    "metadata",
                    "datasets",
                    "evidence_groups",
                    "records_packed",
                    "record_key_templates",
                    "record_nodes",
                },
            )
        with open_evidence(self.pair) as c:
            self.assertEqual(
                c.execute("SELECT * FROM edge_evidence").fetchall(), [(1, 1, 2)]
            )
            self.assertEqual(
                c.execute("SELECT name FROM title_names").fetchone(), ("Example",)
            )
            with self.assertRaises(sqlite3.OperationalError):
                c.execute("DELETE FROM records")
        # A local edit changes the asset checksum; explicitly permitting that
        # edit never permits a different internal-node numbering.
        changed = self.root / "changed.db"
        shutil.copyfile(self.runtime, changed)
        with closing(sqlite3.connect(changed)) as c:
            c.execute("INSERT INTO metadata VALUES('fixture_local_edit','1')")
            c.commit()
        with self.assertRaisesRegex(RuntimeError, "asset checksum"):
            with open_evidence(self.pair, changed):
                pass
        with open_evidence(self.pair, changed, verify_asset=False) as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM edge_evidence").fetchone(), (1,)
            )
        with closing(sqlite3.connect(changed)) as c:
            c.execute(
                "UPDATE identity_values SET native_value=99 WHERE id IN (SELECT id FROM metadata_identity_dictionary WHERE provider='mal' AND external_id='1')"
            )
            c.commit()
        with self.assertRaisesRegex(RuntimeError, "node identifiers"):
            with open_evidence(self.pair, changed, verify_asset=False):
                pass
        with MappingDatabaseBuilder(
            self.root / "rebuild.db", evidence_path=self.root / "rebuild-ev.db"
        ) as b:
            with self.assertRaisesRegex(RuntimeError, "node identifiers"):
                b.copy_dataset_from(self.pair, "fixture", source_runtime_path=changed)
            self.assertEqual(
                b.copy_dataset_from(
                    self.pair, "fixture", source_runtime_path=self.runtime
                ),
                1,
            )
            self.assertEqual(b.finalize(built_at="2026-01-02").evidence, 1)

    def test_unrecognized_evidence_data_aborts(self):
        with closing(sqlite3.connect(self.evidence)) as c:
            c.execute("CREATE TABLE new_observations(value)")
            c.execute("INSERT INTO new_observations VALUES ('do not discard')")
            c.commit()
        with self.assertRaisesRegex(RuntimeError, "storage policy"):
            create_paired_evidence(self.evidence, self.runtime, self.pair)
        self.assertFalse(self.pair.exists())

    def test_record_templates_exact_keys_and_repack(self):
        from anime_mapping_db.storage.evidence_records import create_packed_records

        source = self.root / "keys.db"
        keys = [f"mal:{i:04d}:anilist:{i + 100}" for i in range(40)]
        keys += [
            "01",
            "1",
            "001",
            "0",
            "99999999999999999999999999999",
            "Q001",
            "Mixed:ABC",
            "Mixed:abc",
            "١٢",
            "１２",
            "",
            "x:1:2:3",
            "x:9223372036854775808:y",
            "abc",
            "é:01",
        ]
        with closing(sqlite3.connect(source)) as c:
            c.execute(
                "CREATE TABLE records(id INTEGER PRIMARY KEY,dataset_id INTEGER,record_key TEXT,evidence_group_id INTEGER,weight INTEGER)"
            )
            c.executemany("INSERT INTO records VALUES(?,1,?,1,95)", enumerate(keys, 1))
            c.commit()
        with closing(sqlite3.connect(":memory:")) as c:
            c.execute("ATTACH DATABASE ? AS original", (str(source),))
            c.execute("CREATE TABLE datasets(id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE evidence_groups(id INTEGER PRIMARY KEY)")
            c.execute("INSERT INTO datasets VALUES(1)")
            c.execute("INSERT INTO evidence_groups VALUES(1)")
            create_packed_records(c)
            self.assertEqual(
                c.execute("SELECT record_key FROM records ORDER BY id").fetchall(),
                [(key,) for key in keys],
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM records_packed WHERE template_id<>1"
                ).fetchone(),
                (40,),
            )
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
        create_paired_evidence(self.evidence, self.runtime, self.pair)
        again = self.root / "again.db"
        create_paired_evidence(self.pair, self.runtime, again)
        with (
            open_evidence(self.pair, self.runtime) as a,
            open_evidence(again, self.runtime) as b,
        ):
            self.assertEqual(
                a.execute("SELECT * FROM records").fetchall(),
                b.execute("SELECT * FROM records").fetchall(),
            )
            self.assertEqual(
                a.execute("SELECT * FROM edge_evidence").fetchall(),
                b.execute("SELECT * FROM edge_evidence").fetchall(),
            )
