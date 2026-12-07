from contextlib import closing
import sqlite3
import unittest

from anime_mapping_db.storage.scope_storage import compact_normalized_text


class NormalizedStorageTests(unittest.TestCase):
    def test_lossless_lowercase_only_when_exact(self):
        rows = [
            (1, "Example Title", "example title"),
            (2, "Straße", "strasse"),
            (3, "東京 ABC", "東京 abc"),
            (4, "Ｆｏｏ", "foo"),
            (5, "A  B", "a b"),
            (6, "lower", "lower"),
            (7, "İstanbul", "i̇stanbul"),
            (8, "UPPER", "UPPER"),
        ]
        with closing(sqlite3.connect(":memory:")) as c:
            c.execute(
                "CREATE TABLE metadata_text_dictionary(id INTEGER PRIMARY KEY,name TEXT,normalized_name TEXT)"
            )
            c.execute(
                "CREATE INDEX metadata_text_search ON metadata_text_dictionary(normalized_name)"
            )
            c.executemany("INSERT INTO metadata_text_dictionary VALUES(?,?,?)", rows)
            compact_normalized_text(c)
            self.assertEqual(
                c.execute(
                    "SELECT id,name,normalized_name FROM metadata_text_dictionary ORDER BY id"
                ).fetchall(),
                rows,
            )
            self.assertEqual(
                c.execute(
                    "SELECT id FROM metadata_text_dictionary WHERE normalized_override IS NULL ORDER BY id"
                ).fetchall(),
                [(1,), (3,), (6,)],
            )
            self.assertEqual(
                c.execute(
                    "SELECT id FROM metadata_text_dictionary WHERE normalized_name=?",
                    ("strasse",),
                ).fetchall(),
                [(2,)],
            )
            compact_normalized_text(c)
            self.assertEqual(
                c.execute(
                    "SELECT id,name,normalized_name FROM metadata_text_dictionary ORDER BY id"
                ).fetchall(),
                rows,
            )

    def test_upgrade_legacy_generated_dictionary(self):
        with closing(sqlite3.connect(":memory:")) as c:
            c.execute("""CREATE TABLE metadata_text_dictionary(
                id INTEGER PRIMARY KEY,name TEXT,normalized_override TEXT,
                normalized_name TEXT GENERATED ALWAYS AS(coalesce(normalized_override,name)) VIRTUAL)""")
            c.executemany(
                "INSERT INTO metadata_text_dictionary(id,name,normalized_override) VALUES(?,?,?)",
                [(1, "ABC", "abc"), (2, "Straße", "strasse"), (3, "ABC", None)],
            )
            before = c.execute(
                "SELECT id,name,normalized_name FROM metadata_text_dictionary ORDER BY id"
            ).fetchall()
            compact_normalized_text(c)
            self.assertEqual(
                c.execute(
                    "SELECT id,name,normalized_name FROM metadata_text_dictionary ORDER BY id"
                ).fetchall(),
                before,
            )
            self.assertEqual(
                c.execute(
                    "SELECT id FROM metadata_text_dictionary WHERE normalized_override IS NULL"
                ).fetchall(),
                [(1,)],
            )
