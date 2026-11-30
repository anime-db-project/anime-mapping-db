from __future__ import annotations

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from anime_mapping_db import AnchorResolver, MappingResolver, TitleNameResolver
from anime_mapping_db.anchors import materialize_anchor_index
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.title_names import create_title_names


class ReadSessionTests(unittest.TestCase):
    def test_resolver_sessions_reuse_and_close_connections(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runtime.db"
            with MappingDatabaseBuilder(
                path, evidence_path=Path(tmp) / "evidence.db"
            ) as builder:
                create_title_names(builder.conn)
                builder.conn.execute(
                    "INSERT INTO title_names VALUES ('mal','1','en','primary','Example','example','fixture','title')"
                )
                builder.ingest_dataset(
                    MappingSourceSpec(
                        "fixture", "https://example.invalid", "test", True, "fixture"
                    ),
                    [
                        MappingRecord(
                            "1", {"mal": ("1",), "anilist": ("10",)}, "fixture", 100
                        )
                    ],
                    sha256="fixture",
                    downloaded_at="2026-11-30T00:00:00+00:00",
                )
                builder.finalize(built_at="2026-11-30T00:00:00+00:00")
            materialize_anchor_index(path)
            from scripts.benchmark_lookup import benchmark

            performance = benchmark(path, samples=3, rounds=2, seed=42)
            self.assertEqual(performance["lookups"], performance["session"]["lookups"])
            self.assertEqual(
                performance["mean_targets"], performance["session"]["mean_targets"]
            )
            self.assertEqual(
                set(performance["operations"]),
                {"names", "search", "search_language", "anchor"},
            )
            for entry in performance["operations"].values():
                self.assertEqual(entry["lookups"], entry["session"]["lookups"])
                self.assertEqual(
                    entry["mean_targets"], entry["session"]["mean_targets"]
                )
            for resolver, lookup in (
                (MappingResolver(path), lambda r: r.resolve({"mal": "1"})),
                (TitleNameResolver(path), lambda r: r.search("Example")),
                (AnchorResolver(path), lambda r: r.ids_for(1)),
            ):
                expected = lookup(resolver)
                opened = []
                original = resolver._connect

                def connect():
                    conn = original()
                    opened.append(conn)
                    return conn

                with patch.object(resolver, "_connect", side_effect=connect):
                    with resolver.session() as session:
                        self.assertIs(session, resolver)
                        self.assertEqual(lookup(session), expected)
                        with resolver.session():
                            self.assertEqual(lookup(resolver), expected)
                        self.assertEqual(len(opened), 1)
                        with ThreadPoolExecutor(max_workers=1) as executor:
                            self.assertEqual(
                                executor.submit(lookup, resolver).result(), expected
                            )
                        self.assertEqual(len(opened), 2)
                    with self.assertRaises(sqlite3.ProgrammingError):
                        opened[0].execute("SELECT 1")
                    with self.assertRaisesRegex(RuntimeError, "fixture"):
                        with resolver.session():
                            self.assertEqual(lookup(resolver), expected)
                            raise RuntimeError("fixture")
                    with self.assertRaises(sqlite3.ProgrammingError):
                        opened[-1].execute("SELECT 1")
                    self.assertEqual(lookup(resolver), expected)
