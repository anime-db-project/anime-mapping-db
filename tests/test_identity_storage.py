from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db import (
    MappingResolver,
    AnchorResolver,
    TitleNameResolver,
    open_evidence,
)
from anime_mapping_db.anchors import materialize_anchor_index
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.identifier_types import create_identifier_tables, canonical_alias
from anime_mapping_db.storage.distribution import compact_runtime_database
from anime_mapping_db.storage.paired_evidence import create_paired_evidence
from anime_mapping_db.storage.profiles import create_core_profile
from anime_mapping_db.title_names import create_title_names


class SharedIdentityTests(unittest.TestCase):
    def test_graph_membership_alias_guard_and_paired_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage.db"
            evidence = root / "stage-evidence.db"
            runtime = root / "mappings.db"
            compact_evidence = root / "mappings-evidence.db"
            with MappingDatabaseBuilder(stage, evidence_path=evidence) as b:
                b.ingest_dataset(
                    MappingSourceSpec(
                        "fixture", "https://example.invalid", "test", True, "fixture"
                    ),
                    [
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
                create_title_names(b.conn)
                create_identifier_tables(b.conn)
                b.conn.executemany(
                    "INSERT INTO title_names VALUES(?,?,?,?,?,?,?,?)",
                    [
                        ("mal", "1", "en", "primary", "One", "one", "fixture", "title"),
                        (
                            "mal",
                            "003",
                            "en",
                            "primary",
                            "Only catalogue",
                            "only catalogue",
                            "fixture",
                            "title",
                        ),
                    ],
                )
                b.conn.execute(
                    "INSERT INTO identifier_aliases VALUES('mal','1','mal','2','current','fixture')"
                )
                b.conn.commit()
            materialize_anchor_index(stage)
            compact_runtime_database(stage, runtime)
            with (
                closing(sqlite3.connect(runtime)) as c,
                closing(sqlite3.connect(stage)) as s,
            ):
                self.assertEqual(
                    c.execute("SELECT * FROM nodes ORDER BY id").fetchall(),
                    s.execute("SELECT * FROM nodes ORDER BY id").fetchall(),
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM graph_node_ids").fetchone()[0], 4
                )
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM metadata_identity_dictionary"
                    ).fetchone()[0],
                    5,
                )
                self.assertFalse(
                    c.execute(
                        "SELECT 1 FROM nodes WHERE provider='mal' AND external_id='003'"
                    ).fetchone()
                )
                self.assertIsNone(canonical_alias(c, "mal", "1"))
                self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(
                MappingResolver(stage).resolve({"mal": "1"}),
                MappingResolver(runtime).resolve({"mal": "1"}),
            )
            self.assertEqual(MappingResolver(runtime).resolve({"mal": "003"}), {})
            self.assertEqual(
                TitleNameResolver(runtime).names("mal", "003"),
                TitleNameResolver(stage).names("mal", "003"),
            )
            anchor = AnchorResolver(stage).anchor_for({"mal": "1"})
            self.assertEqual(AnchorResolver(runtime).anchor_for({"mal": "1"}), anchor)
            materialize_anchor_index(runtime, force=True)
            self.assertEqual(AnchorResolver(runtime).anchor_for({"mal": "1"}), anchor)
            create_paired_evidence(evidence, runtime, compact_evidence)
            with open_evidence(compact_evidence, runtime) as c:
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM edge_evidence").fetchone()[0], 2
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM nodes").fetchone()[0], 4
                )
            core = root / "core.db"
            create_core_profile(runtime, core)
            with closing(sqlite3.connect(core)) as c:
                self.assertEqual(
                    c.execute(
                        "SELECT type FROM sqlite_master WHERE name='nodes'"
                    ).fetchone(),
                    ("table",),
                )
                self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(AnchorResolver(core).anchor_for({"mal": "1"}), anchor)
            self.assertEqual(
                MappingResolver(core).resolve({"mal": "1"}),
                MappingResolver(stage).resolve({"mal": "1"}),
            )
