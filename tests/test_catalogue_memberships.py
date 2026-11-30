from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing

from anime_mapping_db.storage.metadata_storage import (
    compact_metadata,
    compact_catalogue_memberships,
)


class CatalogueMembershipTests(unittest.TestCase):
    def test_lossless_shared_sets(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "CREATE TABLE title_catalogue_ids(provider TEXT NOT NULL,external_id TEXT NOT NULL,"
                "dataset TEXT NOT NULL,PRIMARY KEY(provider,external_id,dataset)) WITHOUT ROWID"
            )
            rows = [
                ("mal", "1", "A"),
                ("mal", "1", "B"),
                ("mal", "2", "B"),
                ("mal", "2", "A"),
                ("mal", "3", "A"),
                ("mal", "0001", "B"),
            ]
            conn.executemany("INSERT INTO title_catalogue_ids VALUES (?,?,?)", rows)
            compact_metadata(conn)
            compact_catalogue_memberships(conn)
            self.assertEqual(
                conn.execute(
                    "SELECT * FROM title_catalogue_ids ORDER BY 1,2,3"
                ).fetchall(),
                sorted(rows),
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM metadata_catalogue_sets").fetchone()[
                    0
                ],
                3,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM metadata_catalogue_identity_sets"
                ).fetchone()[0],
                4,
            )
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            compact_catalogue_memberships(conn)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM title_catalogue_ids").fetchone()[0],
                6,
            )

    def test_empty_catalogue(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute(
                "CREATE TABLE title_catalogue_ids(provider TEXT,external_id TEXT,dataset TEXT)"
            )
            compact_metadata(conn)
            compact_catalogue_memberships(conn)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM title_catalogue_ids").fetchone()[0],
                0,
            )
