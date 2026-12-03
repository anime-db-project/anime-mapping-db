from __future__ import annotations

import json
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path
from unittest import TestCase

from anime_mapping_db import MappingResolver, ScopedLinkResolver
from anime_mapping_db.anchors import materialize_anchor_index
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    project_shikimori,
    write_catalogue,
)
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.scoped_links import (
    WIKIDATA_DATASET,
    SHIKIMORI_DATASET,
    enrichment_records,
    verify_movie_enrichment,
    write_wikidata_references,
)
from anime_mapping_db.storage.distribution import compact_runtime_database
from anime_mapping_db.title_names import create_title_names


class ScopeTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "runtime.db"
        self.ev = self.root / "evidence.db"
        self.wiki = self.root / "wiki.json"

    def spec(self, name):
        return MappingSourceSpec(
            name, "https://example.invalid", "fixture", False, "fixture"
        )

    def snapshot(self):
        bindings = []
        for qid, props in [
            (
                "Q1",
                {
                    "P4086": "1",
                    "P8729": "10",
                    "P4947": "100",
                    "P2603": "501",
                    "P345": "tt501",
                },
            ),
            (
                "Q2",
                {
                    "P4086": "2",
                    "P8729": "20",
                    "P4983": "100",
                    "P2603": "502",
                    "P345": "tt502",
                },
            ),
            ("Q3", {"P4086": "3", "P8729": "30", "P4947": "300", "P2603": "503"}),
        ]:
            for prop, value in props.items():
                bindings.append(
                    {
                        "item": {"value": "http://www.wikidata.org/entity/" + qid},
                        "prop": {
                            "value": "http://www.wikidata.org/prop/direct/" + prop
                        },
                        "id": {"value": value},
                    }
                )
        self.wiki.write_text(json.dumps({"results": {"bindings": bindings}}))

    def builder(self):
        b = MappingDatabaseBuilder(self.db, evidence_path=self.ev)
        for qid, mal, ani, shiki, tprovider, tmdb in [
            ("Q1", "1", "10", "1", "tmdb_movie", "100"),
            ("Q2", "2", "20", "2", "tmdb_tv", "100"),
            ("Q3", "3", "30", "3", "tmdb_movie", "300"),
        ]:
            b.ingest_dataset(
                self.spec(qid),
                [
                    MappingRecord(
                        qid,
                        {
                            "wikidata": (qid,),
                            "mal": (mal,),
                            "anilist": (ani,),
                            "shikimori": (shiki,),
                            tprovider: (tmdb,),
                        },
                        "core",
                        100,
                    )
                ],
                sha256=qid,
                downloaded_at="fixture",
            )
        for dataset in (WIKIDATA_DATASET, SHIKIMORI_DATASET):
            b.ingest_dataset(
                self.spec(dataset), [], sha256="fixture", downloaded_at="fixture"
            )
        b.finalize(built_at="fixture")
        create_title_names(b.conn)
        create_catalogue_tables(b.conn)
        create_identifier_tables(b.conn)
        for material, shiki, kp, wa, imdb in [
            ("serial-1", "1", "501", "901", "tt501"),
            ("serial-2", "1", "501", "901", "tt501"),
            ("serial-3", "2", "502", "902", "tt502"),
            ("serial-4", "3", "503", "903", None),
            ("serial-5", "2", "503", "904", None),
        ]:
            b.conn.execute(
                "INSERT INTO source_references VALUES(?,?,?,?,?)",
                ("kodik", material, "shikimori", shiki, "title_reference"),
            )
            for provider, value in [
                ("kinopoisk", kp),
                ("worldart", wa),
                ("imdb", imdb),
            ]:
                if value:
                    b.conn.execute(
                        "INSERT INTO source_references VALUES(?,?,?,?,?)",
                        ("kodik", material, provider, value, "series_or_title"),
                    )
        b.conn.execute(
            "INSERT INTO title_catalogue_references VALUES(?,?,?,?,?,?)",
            ("shikimori", "1", "worldart", "901", "title_reference", SHIKIMORI_DATASET),
        )
        self.snapshot()
        write_wikidata_references(b.conn, self.wiki)
        b.conn.commit()
        return b

    def test_strict_promotion_and_retained_proof(self):
        with self.builder() as b:
            promotions, proof = enrichment_records(
                b.conn, self.wiki, shikimori_collected=True
            )
            retained, _ = enrichment_records(
                b.conn, None, shikimori_collected=True, wikidata_available=True
            )
            self.assertEqual(promotions, retained)
            self.assertEqual(
                set(proof[1]),
                {("kinopoisk", "501"), ("imdb", "tt501"), ("worldart", "901")},
            )
            for dataset, records in promotions.items():
                b.append_dataset_records(dataset, records)
            b.finalize(built_at="fixture")
            verify_movie_enrichment(b.conn, proof)
        materialize_anchor_index(self.db)
        r = MappingResolver(self.db)
        self.assertEqual(r.resolve({"kinopoisk": "501"})["mal"], "1")
        self.assertEqual(r.resolve({"worldart": "901"})["shikimori"], "1")
        self.assertEqual(r.resolve({"kinopoisk": "502"}), {})
        self.assertEqual(r.resolve({"kinopoisk": "503"}), {})
        links = ScopedLinkResolver(self.db)
        self.assertTrue(links.anchors_for("kinopoisk", "501")[0]["identity_member"])
        self.assertEqual(
            links.anchors_for("kinopoisk", "501")[0]["status"], "corroborated"
        )
        self.assertEqual(
            {x["status"] for x in links.anchors_for("kinopoisk", "503")}, {"ambiguous"}
        )
        self.assertEqual(len(links.anchors_for("kinopoisk", "503")), 2)
        self.assertFalse(links.anchors_for("worldart", "902")[0]["identity_member"])
        self.assertEqual(links.anchors_for("worldart", "902")[0]["status"], "ambiguous")
        dest = self.root / "compact.db"
        compact_runtime_database(self.db, dest)
        self.assertEqual(
            ScopedLinkResolver(dest).anchors_for("kinopoisk", "503"),
            links.anchors_for("kinopoisk", "503"),
        )

        expected = links.anchors_for("kinopoisk", "503")
        with closing(sqlite3.connect(dest)) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT type FROM sqlite_master WHERE name='scoped_anchor_link_claims'"
                ).fetchone(),
                ("view",),
            )
        materialize_anchor_index(dest, force=True)
        self.assertEqual(
            ScopedLinkResolver(dest).anchors_for("kinopoisk", "503"), expected
        )
        repacked = self.root / "repacked.db"
        compact_runtime_database(dest, repacked)
        self.assertEqual(
            ScopedLinkResolver(repacked).anchors_for("kinopoisk", "503"), expected
        )

    def test_shikimori_projects_only_exact_animation_links(self):
        row = project_shikimori(
            {
                "id": 1,
                "malId": 1,
                "externalLinks": [
                    {
                        "kind": "world_art",
                        "url": "http://www.world-art.ru/animation/animation.php?id=901",
                    },
                    {
                        "kind": "world_art",
                        "url": "http://www.world-art.ru/cinema/cinema.php?id=901",
                    },
                    {"kind": "kinopoisk", "url": "https://www.kinopoisk.ru/film/501/"},
                    {
                        "kind": "world_art",
                        "url": "https://example.org/animation/animation.php?id=123",
                    },
                ],
            }
        )
        self.assertEqual(
            row["external_references"], {"worldart": ["901"], "kinopoisk": ["501"]}
        )
        path = self.root / "shiki.json"
        path.write_text(json.dumps([row]))
        with closing(sqlite3.connect(self.db)) as c, c:
            create_title_names(c)
            create_catalogue_tables(c)
            write_catalogue(c, "titles_shikimori", SHIKIMORI_DATASET, path)
            self.assertEqual(
                c.execute(
                    "SELECT relation_scope FROM title_catalogue_references WHERE target_provider='worldart'"
                ).fetchone(),
                ("title_reference",),
            )

    def test_alias_lookup_without_guessing(self):
        with self.builder() as b:
            b.conn.execute(
                "INSERT INTO identifier_aliases VALUES(?,?,?,?,?,?)",
                ("animeon_slug", "example", "shikimori", "1", "current", "fixture"),
            )
            b.conn.commit()
        self.assertEqual(
            MappingResolver(self.db).resolve_alias("animeon_slug", "example")[
                "shikimori"
            ],
            "1",
        )
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute(
                "INSERT INTO identifier_aliases VALUES(?,?,?,?,?,?)",
                ("animeon_slug", "example", "shikimori", "2", "historical", "fixture"),
            )
        self.assertEqual(
            MappingResolver(self.db).resolve_alias("animeon_slug", "example"), {}
        )
