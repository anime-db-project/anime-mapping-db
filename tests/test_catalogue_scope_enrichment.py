from __future__ import annotations

import sqlite3
import tempfile
import json
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.anizone import az_row
from anime_mapping_db.collectors import latanime
from anime_mapping_db.identifier_types import NAMESPACE_TYPES
from anime_mapping_db.reporting.release_report import dataset_quality
from anime_mapping_db.work_catalogue import create_work_tables, write_work_catalogue


class ScopeEnrichmentTests(unittest.TestCase):
    def test_anizone_explicit_facts_and_storage(self):
        row = az_row(
            {
                "slug": "abcdefgh",
                "url": "https://anizone.to/anime/abcdefgh",
                "main_title": "Example",
                "type": "TV Series",
                "start_year": 2026,
                "episode_count": 12,
                "is_ongoing": False,
            }
        )
        self.assertEqual(
            row["match_facts"], {"year": "2026", "format": "tv", "episodes": "12"}
        )
        with (
            tempfile.TemporaryDirectory() as tmp,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(tmp) / "source.json"
            p.write_text(json.dumps([row]))
            create_work_tables(c)
            write_work_catalogue(c, "titles_anizone", "fixture", p)
            self.assertEqual(
                c.execute(
                    "SELECT provider,external_id,year,format,episodes FROM work_match_facts"
                ).fetchall(),
                [("anizone", "abcdefgh", "2026", "tv", "12")],
            )
        invalid = az_row(
            {
                "slug": "abcdefgh",
                "url": "https://anizone.to/anime/abcdefgh",
                "main_title": "Example",
                "type": "unrecognized",
                "start_year": "2026",
                "episode_count": True,
            }
        )
        self.assertNotIn("match_facts", invalid)

    def test_latanime_keeps_distinct_editions_without_detail_requests(self):
        origin = latanime.ORIGIN

        def card(slug, title, label):
            return f'<a href="{origin}/anime/{slug}"><div class="seriedetails"><h2 class="my-1">{title}</h2><span class="opacity-75">{label}</span></div></a>'

        html = (
            card("example-latino", "Example Latino", "Latino")
            + card("example-castellano", "Example Castellano", "Castellano")
            + '<a href="https://else.invalid/anime/evil"><div class="seriedetails"><h2>Bad</h2></div></a>'
        )
        calls = []

        def handler(req):
            calls.append(req.url.path)
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow:\n")
            self.assertEqual(req.url.path, "/animes")
            return httpx.Response(200, text=html)

        with (
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
        ):
            rows = latanime.fetch_titles(client, origin + "/animes")
        self.assertEqual(calls, ["/robots.txt", "/animes"])
        self.assertEqual(
            {r["id"] for r in rows}, {"example-latino", "example-castellano"}
        )
        self.assertEqual({r["edition_label"] for r in rows}, {"Latino", "Castellano"})
        self.assertEqual(
            {r["title_names"][0]["name"] for r in rows},
            {"Example Latino", "Example Castellano"},
        )
        self.assertEqual(
            NAMESPACE_TYPES["latanime"][1:], ("unverified_title_scope", "many")
        )

    def test_runtime_membership_is_not_mapping_evidence(self):
        with closing(sqlite3.connect(":memory:")) as c:
            c.executescript("""
            CREATE TABLE title_catalogue_ids(provider TEXT,external_id TEXT,dataset TEXT,PRIMARY KEY(provider,external_id,dataset));
            INSERT INTO title_catalogue_ids VALUES('a','1','source A'),('a','2','source A'),('a','2','source B'),('b','1','source B');
            CREATE TABLE nodes(id INTEGER,provider TEXT,external_id TEXT);
            INSERT INTO nodes VALUES(1,'a','2');
            CREATE TABLE title_names(provider TEXT,external_id TEXT,dataset TEXT,name TEXT);
            INSERT INTO title_names VALUES('a','1','source A','Primary'),('a','1','source A','Alias'),('a','2','source B','Title');
            CREATE TABLE title_catalogue_references(dataset TEXT,provider TEXT,external_id TEXT,target_provider TEXT,target_id TEXT);
            INSERT INTO title_catalogue_references VALUES('source A','a','1','mal','10');
            """)
            q = dataset_quality(c)
            self.assertEqual(
                q["source A"],
                {
                    "registry_ids": 2,
                    "exclusive_registry_ids": 1,
                    "graph_member_ids": 1,
                    "named_ids": 1,
                    "name_claims": 2,
                    "reference_claims": 1,
                },
            )
            self.assertEqual(q["source B"]["registry_ids"], 2)
            self.assertEqual(q["source B"]["exclusive_registry_ids"], 1)
            self.assertEqual(q["source B"]["graph_member_ids"], 1)

    def test_graph_member_not_necessarily_mapped(self):
        with closing(sqlite3.connect(":memory:")) as c:
            c.executescript("""
                CREATE TABLE title_catalogue_ids(provider TEXT,external_id TEXT,dataset TEXT);
                INSERT INTO title_catalogue_ids VALUES('a','1','A'),('a','2','A'),('b','1','A'),('b','2','A'),('a','3','A');
                CREATE TABLE nodes(id INTEGER,provider TEXT,external_id TEXT);
                INSERT INTO nodes VALUES(1,'a','1'),(2,'a','2'),(3,'b','1'),(4,'b','2');
                CREATE TABLE entity_nodes(entity_id INTEGER,node_id INTEGER);
                INSERT INTO entity_nodes VALUES(1,1),(1,3),(2,2),(3,4);
                CREATE TABLE conflicts(source_node INTEGER,target_provider TEXT);
                INSERT INTO conflicts VALUES(3,'a'),(3,'c');
            """)
            item = dataset_quality(c)["A"]
            self.assertEqual(item["registry_ids"], 5)
            self.assertEqual(item["graph_member_ids"], 4)
            self.assertEqual(item["mapped_ids"], 1)
            self.assertEqual(item["conflicting_ids"], 1)
            self.assertEqual(item["mapped_registry_share"], 0.2)
