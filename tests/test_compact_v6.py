from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db import MappingResolver, TitleNameResolver
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.storage.distribution import (
    compact_runtime_database,
    compact_evidence_database,
)
from anime_mapping_db.title_names import create_title_names


class CompactV6Tests(unittest.TestCase):
    def test_graph_and_name_provenance_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime, evidence = root / "runtime.db", root / "evidence.db"
            with MappingDatabaseBuilder(runtime, evidence_path=evidence) as b:
                spec = MappingSourceSpec(
                    "fixture", "https://example.invalid", "test", True, "fixture"
                )
                b.ingest_dataset(
                    spec,
                    [
                        MappingRecord(
                            "1", {"mal": ("1",), "anilist": ("10",)}, "fixture", 95
                        ),
                        MappingRecord(
                            "2", {"mal": ("1",), "anidb": ("20",)}, "fixture", 55
                        ),
                        MappingRecord(
                            "3", {"mal": ("2",), "anilist": ("11",)}, "fixture", 95
                        ),
                    ],
                    sha256="fixture",
                    downloaded_at="2026-01-01",
                )
                b.finalize(built_at="2026-01-01")
                claims = [
                    (
                        "mal",
                        "1",
                        "en",
                        "primary",
                        "Example",
                        "example",
                        "source-a",
                        "title",
                    ),
                    (
                        "mal",
                        "1",
                        "en",
                        "alias",
                        "Example",
                        "example",
                        "source-b",
                        "aliases",
                    ),
                    (
                        "mal",
                        "1",
                        "ja-Latn",
                        "primary",
                        "Example",
                        "example",
                        "source-a",
                        "title",
                    ),
                    (
                        "mal",
                        "2",
                        "en",
                        "primary",
                        "Example",
                        "example",
                        "source-a",
                        "title",
                    ),
                    (
                        "mal",
                        "2",
                        "en",
                        "alias",
                        "Example",
                        "example",
                        "source-b",
                        "aliases",
                    ),
                ]
                for conn in (b.conn, b.evidence_conn):
                    create_title_names(conn)
                    conn.executemany(
                        "INSERT INTO title_names VALUES (?,?,?,?,?,?,?,?)", claims
                    )
                    conn.commit()
            compact, compact_ev = root / "compact.db", root / "compact-ev.db"
            compact_runtime_database(runtime, compact)
            compact_evidence_database(evidence, compact_ev)
            with closing(sqlite3.connect(runtime)) as original:
                edges = original.execute(
                    "SELECT * FROM edges ORDER BY a_node,b_node"
                ).fetchall()
                self.assertEqual({row[3] for row in edges}, {"accepted", "candidate"})
            for path in (compact, compact_ev):
                with closing(sqlite3.connect(path)) as c:
                    self.assertEqual(
                        c.execute(
                            "SELECT * FROM title_names ORDER BY 1,2,3,4,5,6,7,8"
                        ).fetchall(),
                        sorted(claims),
                    )
                    self.assertEqual(
                        c.execute(
                            "SELECT COUNT(*) FROM title_names_grouped"
                        ).fetchone()[0],
                        3,
                    )
                    self.assertEqual(
                        c.execute("SELECT COUNT(*) FROM name_claim_sets").fetchone()[0],
                        2,
                    )
                    self.assertEqual(
                        c.execute("SELECT COUNT(*) FROM title_names_packed").fetchone()[
                            0
                        ],
                        5,
                    )
                    self.assertEqual(
                        c.execute("PRAGMA integrity_check").fetchone(), ("ok",)
                    )
                    self.assertEqual(
                        c.execute("PRAGMA foreign_key_check").fetchall(), []
                    )
            with closing(sqlite3.connect(compact)) as c:
                self.assertEqual(
                    c.execute("SELECT * FROM edges ORDER BY a_node,b_node").fetchall(),
                    edges,
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM edge_metric_dictionary").fetchone()[
                        0
                    ],
                    2,
                )
                self.assertEqual(
                    c.execute(
                        "SELECT type FROM sqlite_master WHERE name='edges'"
                    ).fetchone(),
                    ("view",),
                )
            for provider, external in (
                ("mal", "1"),
                ("mal", "2"),
                ("anilist", "10"),
                ("anidb", "20"),
            ):
                self.assertEqual(
                    MappingResolver(runtime).resolve({provider: external}),
                    MappingResolver(compact).resolve({provider: external}),
                )
                self.assertEqual(
                    TitleNameResolver(runtime).names(provider, external),
                    TitleNameResolver(compact).names(provider, external),
                )
            for lang in (None, "en", "ja-Latn", "ru"):
                self.assertEqual(
                    TitleNameResolver(runtime).search("Example", language=lang),
                    TitleNameResolver(compact).search("Example", language=lang),
                )
            # Repack the distribution, not just staging.
            again = root / "again.db"
            compact_runtime_database(compact, again)
            with closing(sqlite3.connect(again)) as c:
                self.assertEqual(
                    c.execute("SELECT * FROM edges ORDER BY a_node,b_node").fetchall(),
                    edges,
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM title_names").fetchone()[0], 5
                )
            # Old distribution consumers can seed evidence with the same pair rows.
            with MappingDatabaseBuilder(
                root / "rebuilt.db", evidence_path=root / "rebuilt-ev.db"
            ) as b:
                self.assertEqual(b.copy_dataset_from(compact_ev, "fixture"), 3)
                b.finalize(built_at="2026-01-01")
                self.assertEqual(
                    b.conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
                    len(edges),
                )
