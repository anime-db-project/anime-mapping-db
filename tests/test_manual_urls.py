from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.database import MappingDatabaseBuilder
from anime_mapping_db.manual_urls import load_manual_urls
from anime_mapping_db.storage.distribution import (
    compact_evidence_database,
    compact_runtime_database,
)
from anime_mapping_db.title_urls import URLResolver, create_url_tables


class ManualURLTests(unittest.TestCase):
    def config(self):
        return {
            "version": 1,
            "providers": {
                "mal": {
                    "origins": [
                        {
                            "url": "https://myanimelist.net",
                            "kind": "official",
                            "preferred": True,
                            "evidence": "manual fixture",
                        },
                        {
                            "url": "https://unverified.example.com",
                            "kind": "candidate",
                            "preferred": False,
                            "evidence": "unverified",
                        },
                    ],
                    "templates": [
                        {
                            "origin": "https://myanimelist.net",
                            "path": "/anime/{id}",
                            "id_pattern": "[1-9][0-9]*",
                            "evidence": "manual fixture",
                        },
                    ],
                },
                "imdb": {
                    "origins": [
                        {
                            "url": "https://www.imdb.com",
                            "kind": "official",
                            "preferred": True,
                            "evidence": "manual fixture",
                        },
                    ],
                    "templates": [],
                },
            },
        }

    def test_curated_and_automatic_claims_remain_separate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime, evidence = root / "build.db", root / "evidence-build.db"
            with MappingDatabaseBuilder(runtime, evidence_path=evidence) as builder:
                for conn in (builder.conn, builder.evidence_conn):
                    create_url_tables(conn)
                    load_manual_urls(conn, self.config())
                    conn.executemany(
                        "INSERT INTO nodes(provider,external_id) VALUES (?,?)",
                        [
                            ("mal", "11"),
                            ("mal", "12"),
                            ("mal", "13"),
                            ("mal", "14"),
                            ("mal", "wrong"),
                        ],
                    )
                    conn.executemany(
                        "INSERT INTO title_url_parts VALUES (?,?,?,?,?,?,?,?,?,?)",
                        [
                            (
                                "mal",
                                str(i),
                                "https",
                                "myanimelist.net",
                                "/anime/",
                                "",
                                "1",
                                "fixture",
                                "sources",
                                "observed",
                            )
                            for i in (11, 12, 13)
                        ],
                    )
                    conn.commit()
            compact_runtime_database(runtime, root / "runtime.db")
            compact_evidence_database(evidence, root / "evidence.db")
            for db in (runtime, root / "runtime.db", root / "evidence.db"):
                resolver = URLResolver(db)
                self.assertEqual(
                    resolver.source_urls("mal"), ["https://myanimelist.net"]
                )
                self.assertEqual(resolver.source_url("imdb"), "https://www.imdb.com")
                self.assertEqual(
                    resolver.source_url_catalogue("mal"),
                    [{"url": "https://myanimelist.net", "basis": "hybrid"}],
                )
                template = resolver.template_catalogue("mal")[0]
                self.assertEqual(template["basis"], "hybrid")
                self.assertEqual(template["generation_allowed"], 1)
                self.assertEqual(
                    resolver.url_for("mal", "11"), "https://myanimelist.net/anime/11"
                )
                self.assertEqual(resolver.urls("mal", "11")[0]["basis"], "observed")
                self.assertEqual(
                    resolver.url_for("mal", "14"), "https://myanimelist.net/anime/14"
                )
                self.assertEqual(
                    resolver.generated_urls("mal", "14")[0]["basis"], "generated"
                )
                self.assertEqual(resolver.urls("mal", "14"), [])
                self.assertIsNone(resolver.url_for("mal", "14", allow_generated=False))
                self.assertIsNone(resolver.url_for("mal", "wrong"))
                self.assertIsNone(resolver.url_for("mal", "99999"))
                self.assertEqual(
                    resolver.ids_from_url("https://myanimelist.net/anime/14"), []
                )
                with closing(sqlite3.connect(db)) as conn:
                    self.assertEqual(
                        conn.execute("SELECT COUNT(*) FROM title_urls").fetchone()[0], 3
                    )
                    self.assertEqual(
                        conn.execute("PRAGMA foreign_key_check").fetchall(), []
                    )

    def test_invalid_manual_config_does_not_replace_previous_claims(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            create_url_tables(conn)
            load_manual_urls(conn, self.config())
            bad = self.config()
            bad["providers"]["mal"]["templates"][0]["path"] = "/player/{id}"
            with self.assertRaises(ValueError):
                load_manual_urls(conn, bad)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM manual_title_templates").fetchone()[
                    0
                ],
                1,
            )

    def test_telegram_composite_links_for_known_ids(self):
        from anime_mapping_db.collectors.title_catalogues import create_catalogue_tables
        from anime_mapping_db.identifier_types import create_identifier_tables
        from anime_mapping_db.title_names import create_title_names

        with tempfile.TemporaryDirectory() as temporary:
            db = Path(temporary) / "links.db"
            with closing(sqlite3.connect(db)) as conn:
                create_identifier_tables(conn)
                create_title_names(conn)
                create_url_tables(conn)
                create_catalogue_tables(conn)
                load_manual_urls(conn)
                conn.executemany(
                    "INSERT INTO title_catalogue_ids VALUES (?, ?, ?)",
                    [
                        ("onwave_telegram_topic", "100:50", "fixture"),
                        ("onwave_telegram_topic", "100:1", "fixture"),
                        ("onwave_telegram_topic", "100:0", "fixture"),
                        ("onwave_telegram_topic", "100:5/6", "fixture"),
                        ("dublyazhnaya_telegram_message", "200:12", "fixture"),
                        ("dublyazhnaya_telegram_title", "200:" + "a" * 32, "fixture"),
                    ],
                )
                conn.commit()
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(), []
                )
            resolver = URLResolver(db)
            self.assertEqual(
                resolver.url_for("onwave_telegram_topic", "100:50"),
                "https://t.me/c/100/50",
            )
            self.assertEqual(
                resolver.url_for("dublyazhnaya_telegram_message", "200:12"),
                "https://t.me/c/200/12",
            )
            self.assertEqual(
                resolver.generated_urls("onwave_telegram_topic", "100:50")[0]["basis"],
                "generated",
            )
            self.assertIsNone(
                resolver.url_for(
                    "onwave_telegram_topic", "100:50", allow_generated=False
                )
            )
            self.assertIsNone(resolver.url_for("onwave_telegram_topic", "100:1"))
            self.assertIsNone(resolver.url_for("onwave_telegram_topic", "100:0"))
            self.assertIsNone(resolver.url_for("onwave_telegram_topic", "100:5/6"))
            self.assertIsNone(resolver.url_for("onwave_telegram_topic", "100:999"))
            self.assertIsNone(
                resolver.url_for("dublyazhnaya_telegram_title", "200:" + "a" * 32)
            )
            self.assertEqual(
                resolver.urls("dublyazhnaya_telegram_message", "200:12"), []
            )

    def test_packaged_curated_registry_is_valid(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            create_url_tables(conn)
            load_manual_urls(conn)
            self.assertGreater(
                conn.execute("SELECT COUNT(*) FROM manual_url_templates").fetchone()[0],
                30,
            )
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
