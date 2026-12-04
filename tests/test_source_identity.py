from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.identifier_types import (
    IdentifierResolver,
    create_identifier_tables,
)
from anime_mapping_db.source_identity import create_source_views


class SourceIdentityTests(unittest.TestCase):
    def test_typed_lookup_and_legacy_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "typed.db"
            with closing(sqlite3.connect(db)) as conn:
                create_identifier_tables(conn)
                conn.execute("CREATE TABLE nodes(provider TEXT, external_id TEXT)")
                conn.executemany(
                    "INSERT INTO nodes VALUES (?,?)",
                    [
                        ("animego", "123"),
                        ("animego", "456"),
                        ("tmdb_movie", "42"),
                        ("tmdb_tv", "42"),
                        ("bsto_series", "example"),
                        ("bsto_season", "example?s=2"),
                    ],
                )
                conn.executemany(
                    "INSERT INTO identifier_aliases VALUES (?,?,?,?,?,?)",
                    [
                        ("animego_slug", "123", "animego", "456", "current", "fixture"),
                        (
                            "animego_slug",
                            "old",
                            "animego",
                            "456",
                            "historical",
                            "fixture",
                        ),
                        (
                            "animego_slug",
                            "reused",
                            "animego",
                            "123",
                            "current",
                            "fixture",
                        ),
                        (
                            "animego_slug",
                            "reused",
                            "animego",
                            "456",
                            "historical",
                            "fixture",
                        ),
                    ],
                )
                conn.execute(
                    "CREATE TABLE title_catalogue_ids(provider TEXT, external_id TEXT, dataset TEXT)"
                )
                conn.execute(
                    "INSERT INTO title_catalogue_ids VALUES ('animego_slug','123','fixture')"
                )
                create_source_views(conn)
                self.assertEqual(
                    conn.execute(
                        "SELECT namespace FROM source_namespaces WHERE namespace='animego'"
                    ).fetchall(),
                    [("animego",)],
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT entity_type,id_type,value FROM typed_identifier_registry "
                        "WHERE namespace='animego' AND value='123' ORDER BY id_type"
                    ).fetchall(),
                    [("title", "id", "123"), ("title", "slug", "123")],
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM typed_identifier_aliases"
                    ).fetchone(),
                    (4,),
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT type FROM sqlite_master WHERE name='identifier_namespaces'"
                    ).fetchone(),
                    ("view",),
                )
                conn.commit()
            resolver = IdentifierResolver(db)
            self.assertIsNone(resolver.canonical("animego", "123"))
            self.assertEqual(
                resolver.canonical("animego", "123", id_type="id"),
                ("animego", "123"),
            )
            self.assertEqual(
                resolver.canonical("animego", "123", id_type="slug"),
                ("animego", "456"),
            )
            self.assertEqual(
                resolver.canonical("animego_slug", "old"),
                ("animego", "456"),
            )
            self.assertIsNone(resolver.canonical("animego", "reused", id_type="slug"))
            self.assertIsNone(resolver.canonical("tmdb", "42"))
            self.assertEqual(
                resolver.canonical("tmdb", "42", entity_type="movie"),
                ("tmdb_movie", "42"),
            )
            self.assertEqual(
                resolver.canonical("bsto", "example?s=2", entity_type="season"),
                ("bsto_season", "example?s=2"),
            )
            self.assertEqual(
                {
                    (row["id_type"], row["value"], row["status"])
                    for row in resolver.identifiers("animego", "456")
                },
                {
                    ("id", "456", "canonical"),
                    ("slug", "123", "current"),
                    ("slug", "old", "historical"),
                    ("slug", "reused", "historical"),
                },
            )
