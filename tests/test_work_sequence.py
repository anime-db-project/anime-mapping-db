from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.shikimori import project_shikimori, fetch_titles
from anime_mapping_db.collectors.anilist import project_anilist
from anime_mapping_db.work_catalogue import (
    create_work_tables,
    write_work_catalogue,
    WorkResolver,
)
from anime_mapping_db.title_names import create_title_names, write_title_names


class WorkSequenceTests(unittest.TestCase):
    def test_explicit_shikimori_anime_relations_only(self):
        item = {
            "id": "1",
            "name": "Example",
            "related": [
                {"id": "999", "relationKind": "sequel", "anime": {"id": "2"}},
                {"id": "998", "relationKind": "prequel", "anime": {"id": "3"}},
                {"relationKind": "adaptation", "manga": {"id": "2"}},
                {"relationKind": "sequel", "anime": {"id": "1"}},
                {"relationKind": "sequel", "anime": {"id": "bad"}},
                {"relationKind": "unknown", "anime": {"id": "6"}},
                None,
            ],
        }
        row = project_shikimori(item)
        self.assertEqual(
            [(r["id"], r["relation"], r["provider"]) for r in row["work_relations"]],
            [("2", "sequel", "shikimori"), ("3", "prequel", "shikimori")],
        )
        calls = []

        def handle(request):
            calls.append(json.loads(request.content)["query"])
            return httpx.Response(200, json={"data": {"animes": [item]}})

        with (
            httpx.Client(transport=httpx.MockTransport(handle)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            self.assertEqual(
                fetch_titles(client, "https://example.org/api/graphql", max_pages=1),
                [row],
            )
        self.assertEqual(len(calls), 1)
        self.assertIn("related{relationKind anime{id}}", calls[0])
        self.assertEqual(calls[0].count("{"), calls[0].count("}"))

    def test_malformed_anilist_optional_edges_do_not_discard_title(self):
        row = project_anilist(
            {
                "id": 1,
                "relations": {
                    "edges": [
                        None,
                        {"node": None},
                        {"node": "x"},
                        {"relationType": "SEQUEL", "node": {"id": 2, "type": "ANIME"}},
                    ]
                },
            }
        )
        self.assertEqual(len(row["work_relations"]), 1)
        self.assertEqual(row["work_relations"][0]["id"], "2")

    def test_sequence_evidence_is_read_only_and_respects_scope_and_direction(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "mapping.db"
            data = root / "data.json"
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
                c.executescript("""
                    CREATE TABLE identifier_namespaces(namespace TEXT,source TEXT,identifier_type TEXT,cardinality TEXT);
                    INSERT INTO identifier_namespaces VALUES('mal','mal','title','one'),('anilist','anilist','title','one'),('shikimori','shikimori','title','one'),('kitsu','kitsu','title','one');
                    CREATE TABLE nodes(id INTEGER PRIMARY KEY,provider TEXT,external_id TEXT);
                    CREATE TABLE entity_nodes(node_id INTEGER,entity_id INTEGER);
                    CREATE TABLE entities(entity_id INTEGER,anchor_id INTEGER);
                    CREATE TABLE conflicts(source_node INTEGER,target_provider TEXT);
                    INSERT INTO nodes VALUES(1,'mal','1'),(2,'anilist','2'),(3,'shikimori','3'),(4,'kitsu','4'),(5,'mal','5'),(6,'kitsu','6');
                    INSERT INTO entity_nodes VALUES(1,1),(2,1),(3,1),(4,1),(5,2),(6,3);
                    INSERT INTO entities VALUES(1,100),(2,200),(3,300);
                """)
                for importer, native, fmt in [
                    ("titles_mal", "7", "tv"),
                    ("titles_anilist", "8", "tv"),
                    ("titles_shikimori", "9", "tv"),
                    ("titles_kitsu", "10", "movie"),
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
                c.executemany(
                    "INSERT INTO work_relation_claims VALUES(?,?,?,?,?,?,?,?)",
                    [
                        ("mal", "7", "prequel", "mal", "1", "", "A", "related"),
                        ("anilist", "2", "sequel", "anilist", "8", "", "B", "related"),
                        (
                            "shikimori",
                            "9",
                            "sequel",
                            "shikimori",
                            "3",
                            "",
                            "C",
                            "related",
                        ),
                        ("kitsu", "10", "prequel", "kitsu", "4", "", "D", "related"),
                        ("mal", "7", "has_member", "mal", "5", "", "A", "franchise"),
                        (
                            "anilist",
                            "8",
                            "has_member",
                            "anilist",
                            "2",
                            "",
                            "B",
                            "franchise",
                        ),
                    ],
                )
                c.commit()
            r = WorkResolver(db)
            result = r.sequence_candidates("mal", "7")
            self.assertEqual(
                [(x["provider"], x["external_id"]) for x in result], [("anilist", "8")]
            )
            self.assertEqual(result[0]["reason"], "exact_shared_names_and_sequence")
            self.assertEqual(result[0]["sequence_evidence"][0]["anchor_id"], 100)
            self.assertEqual(
                result[0]["sequence_evidence"][0]["candidate_claims"][0]["dataset"], "B"
            )
            self.assertFalse({"year", "episodes"} & result[0].keys())
            with closing(sqlite3.connect(db)) as c:
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM nodes").fetchone()[0], 6
                )
                c.execute("INSERT INTO conflicts VALUES(2,'mal')")
                c.commit()
            self.assertEqual(r.sequence_candidates("mal", "7"), [])

    def test_missing_database_and_limit(self):
        with TemporaryDirectory() as tmp:
            r = WorkResolver(Path(tmp) / "missing.db")
            self.assertEqual(r.sequence_candidates("mal", "7"), [])
            with self.assertRaises(ValueError):
                r.sequence_candidates("mal", "7", limit=0)
