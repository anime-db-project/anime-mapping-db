from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from anime_mapping_db import URLResolver
from anime_mapping_db.storage.metadata_storage import compact_metadata
from anime_mapping_db.storage.url_storage import compact_url_reverse
from anime_mapping_db.title_urls import create_url_tables, _parts


class SparseURLStorageTests(unittest.TestCase):
    def test_literal_embedded_and_long_paths_roundtrip(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "urls.db"
            long_id = "abc-" * 45 + "end"
            claims = [
                ("fixture", "7", "https://example.com/anime/7", "source A", "card"),
                ("fixture", "7", "https://example.com/anime/7", "source B", "alias"),
                (
                    "fixture",
                    "8",
                    "https://example.com/anime/title-without-id",
                    "source A",
                    "card",
                ),
                (
                    "fixture",
                    "9",
                    "https://example.com/anime/title-without-id",
                    "source B",
                    "card",
                ),
                (
                    "fixture",
                    long_id,
                    "https://example.com/anime/" + long_id,
                    "source A",
                    "card",
                ),
                (
                    "fixture",
                    "11",
                    "https://example.com/anime/11/11",
                    "source A",
                    "card",
                ),
                (
                    "fixture",
                    "12",
                    "https://example.com/作品/12-日本",
                    "source A",
                    "card",
                ),
            ]
            addresses = [x[2] for x in claims] + [
                "https://example.com/anime/" + "unknown-" * 50 + "end",
                "https://example.com/anime/999",
                "https://other.example.com/anime/7",
            ]
            with closing(sqlite3.connect(db)) as c:
                create_url_tables(c)
                c.executemany(
                    "INSERT INTO title_url_parts VALUES(?,?,?,?,?,?,?,?,?,?)",
                    [_parts(*claim) for claim in claims],
                )
                c.commit()
                resolver = URLResolver(db)
                expected = [resolver.ids_from_url(u) for u in addresses]
                expected_urls = c.execute(
                    "SELECT * FROM title_urls ORDER BY 1,2,3,4,5,6"
                ).fetchall()
                self.assertEqual(
                    expected[2],
                    [
                        {"provider": "fixture", "external_id": "8"},
                        {"provider": "fixture", "external_id": "9"},
                    ],
                )
                compact_metadata(c)
                c.commit()
                self.assertEqual(
                    [resolver.ids_from_url(u) for u in addresses], expected
                )
                compact_url_reverse(c)
                c.commit()
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM title_url_literal_lookup"
                    ).fetchone()[0],
                    3,
                )
                self.assertFalse(
                    c.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='title_url_parts_packed_reverse'"
                    ).fetchone()
                )
                self.assertEqual(
                    c.execute(
                        "SELECT * FROM title_urls ORDER BY 1,2,3,4,5,6"
                    ).fetchall(),
                    expected_urls,
                )
                self.assertEqual(
                    [resolver.ids_from_url(u) for u in addresses], expected
                )
                self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(
                    c.execute("PRAGMA integrity_check").fetchone(), ("ok",)
                )
                compact_url_reverse(c)
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM title_url_literal_lookup"
                    ).fetchone()[0],
                    3,
                )
