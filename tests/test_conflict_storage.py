import sqlite3
import unittest
from contextlib import closing

from anime_mapping_db.storage.conflict_storage import REASON, compact_conflict_reason


class ConflictStorageTests(unittest.TestCase):
    def test_homogeneous_reason_and_foreign_key(self):
        for mixed in (False, True):
            with closing(sqlite3.connect(":memory:")) as c:
                c.executescript("""
                    CREATE TABLE nodes(id INTEGER PRIMARY KEY);
                    INSERT INTO nodes VALUES(1),(2);
                    CREATE TABLE conflicts(source_node INTEGER NOT NULL REFERENCES nodes(id),
                      target_provider TEXT NOT NULL,candidate_ids_json TEXT NOT NULL,reason TEXT NOT NULL,
                      PRIMARY KEY(source_node,target_provider)) WITHOUT ROWID;
                    CREATE TABLE classifications(source_node INTEGER,target_provider TEXT,
                      FOREIGN KEY(source_node,target_provider) REFERENCES conflicts(source_node,target_provider));
                """)
                c.executemany(
                    "INSERT INTO conflicts VALUES(?,?,?,?)",
                    [
                        (1, "mal", '["1","2"]', REASON),
                        (2, "anilist", '["3","4"]', "different" if mixed else REASON),
                    ],
                )
                c.execute("INSERT INTO classifications VALUES(1,'mal')")
                before = c.execute("SELECT * FROM conflicts ORDER BY 1,2").fetchall()
                compact_conflict_reason(c)
                self.assertEqual(
                    c.execute("SELECT * FROM conflicts ORDER BY 1,2").fetchall(), before
                )
                self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
                hidden = next(
                    x[6]
                    for x in c.execute("PRAGMA table_xinfo(conflicts)")
                    if x[1] == "reason"
                )
                self.assertEqual(bool(hidden), not mixed)
                compact_conflict_reason(c)
                self.assertEqual(
                    c.execute("SELECT * FROM conflicts ORDER BY 1,2").fetchall(), before
                )
