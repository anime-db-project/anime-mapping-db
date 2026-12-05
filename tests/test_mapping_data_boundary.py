from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.storage.distribution import (
    assert_no_matching_facts,
    strip_matching_facts,
)
from anime_mapping_db.work_catalogue import (
    create_work_tables,
    write_work_catalogue,
    WorkResolver,
)
from anime_mapping_db.title_names import create_title_names, write_title_names


class MappingDataBoundaryTests(unittest.TestCase):
    def test_build_only_facts_never_persist_and_conflicting_formats_remain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "mapping.db"
            data = root / "source.json"
            with closing(sqlite3.connect(db)) as c:
                create_work_tables(c)
                data.write_text(
                    json.dumps(
                        [
                            {
                                "id": "7",
                                "match_facts": {
                                    "year": "2020",
                                    "format": "tv",
                                    "episodes": "12",
                                },
                            }
                        ]
                    )
                )
                write_work_catalogue(c, "titles_mal", "source A", data)
                data.write_text(
                    json.dumps(
                        [
                            {
                                "id": "7",
                                "match_facts": {
                                    "year": "2021",
                                    "format": "ova",
                                    "episodes": "2",
                                },
                            }
                        ]
                    )
                )
                write_work_catalogue(c, "titles_mal", "source B", data)
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM temp.work_match_facts").fetchone()[
                        0
                    ],
                    2,
                )
                assert_no_matching_facts(c)
                c.commit()
            with closing(sqlite3.connect(db)) as c:
                assert_no_matching_facts(c)
                self.assertFalse(
                    c.execute(
                        "SELECT name FROM sqlite_temp_master WHERE name='work_match_facts'"
                    ).fetchall()
                )
                self.assertEqual(
                    c.execute("SELECT * FROM work_formats ORDER BY dataset").fetchall(),
                    [("mal", "7", "tv", "source A"), ("mal", "7", "ova", "source B")],
                )
            self.assertEqual(
                {x["format"] for x in WorkResolver(db).formats("mal", "7")},
                {"tv", "ova"},
            )

    def test_legacy_facts_migration_preserves_only_valid_formats(self):
        with closing(sqlite3.connect(":memory:")) as c:
            c.executescript("""
                CREATE TABLE work_match_facts(provider TEXT,external_id TEXT,year TEXT,format TEXT,episodes TEXT,dataset TEXT);
                INSERT INTO work_match_facts VALUES('mal','7','2020','tv','12','A'),('mal','7','2021','tv','13','A'),('mal','7','2020','ova','2','B'),('mal','8','2020','','12','A'),('mal','9','2020','unknown','1','A');
            """)
            strip_matching_facts(c)
            assert_no_matching_facts(c)
            self.assertEqual(
                c.execute("SELECT * FROM work_formats ORDER BY dataset").fetchall(),
                [("mal", "7", "tv", "A"), ("mal", "7", "ova", "B")],
            )
            strip_matching_facts(c)
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM work_formats").fetchone()[0], 2
            )

    def test_offline_carry_forward_has_format_but_no_private_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "prior.db"
            with closing(sqlite3.connect(old)) as c:
                c.execute(
                    "CREATE TABLE work_match_facts(provider TEXT,external_id TEXT,year TEXT,format TEXT,episodes TEXT,dataset TEXT)"
                )
                c.execute(
                    "INSERT INTO work_match_facts VALUES('mal','7','2020','tv','12','A')"
                )
                c.commit()
            with closing(sqlite3.connect(":memory:")) as c:
                create_work_tables(c)
                write_work_catalogue(c, "titles_mal", "A", None, old)
                self.assertEqual(
                    c.execute("SELECT * FROM work_formats").fetchall(),
                    [("mal", "7", "tv", "A")],
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM temp.work_match_facts").fetchone()[
                        0
                    ],
                    0,
                )
                assert_no_matching_facts(c)

    def test_candidates_use_formats_without_year_or_episode_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "mapping.db"
            data = root / "source.json"
            claims = [
                {
                    "name": "Example name",
                    "language": "en",
                    "kind": "primary",
                    "field": "title",
                },
                {
                    "name": "Other example name",
                    "language": "en",
                    "kind": "alias",
                    "field": "alias",
                },
            ]
            with closing(sqlite3.connect(db)) as c:
                create_work_tables(c)
                create_title_names(c)
                # minimal resolver-facing graph schema
                c.executescript("""
                CREATE TABLE identifier_namespaces(namespace TEXT,source TEXT,identifier_type TEXT,cardinality TEXT);
                INSERT INTO identifier_namespaces VALUES('mal','mal','title','one'),('anilist','anilist','title','one'),('kitsu','kitsu','title','one');
                CREATE TABLE nodes(id INTEGER,provider TEXT,external_id TEXT);
                CREATE TABLE entity_nodes(node_id INTEGER,entity_id INTEGER);
                CREATE TABLE entities(entity_id INTEGER,anchor_id INTEGER);
                """)
                for importer, native, fmt in [
                    ("titles_mal", "7", "tv"),
                    ("titles_anilist", "8", "movie"),
                    ("titles_kitsu", "9", "tv"),
                ]:
                    data.write_text(
                        json.dumps(
                            [
                                {
                                    "id": native,
                                    "title_names": claims,
                                    "match_facts": {"format": fmt},
                                }
                            ]
                        )
                    )
                    write_title_names(c, importer, importer, data)
                    write_work_catalogue(c, importer, importer, data)
                c.commit()
            candidates = WorkResolver(db).candidates("mal", "7")
            self.assertEqual(
                [(x["provider"], x["external_id"]) for x in candidates],
                [("kitsu", "9")],
            )
            self.assertFalse({"year", "episodes"} & candidates[0].keys())
