from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db import URLResolver
from anime_mapping_db.collectors.title_catalogues import project_anilist
from anime_mapping_db.importers.aggregate_urls import normalize_snapshot
from anime_mapping_db.storage.metadata_storage import compact_metadata
from anime_mapping_db.title_urls import (
    create_url_tables,
    observed_url,
    split_public_url,
    write_title_urls,
)


class TitleURLTests(unittest.TestCase):
    def test_explicit_links_survive_normalization_and_compaction(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "raw.json"
            path.write_text(
                json.dumps(
                    {
                        "data": [
                            {
                                "sources": [
                                    "https://myanimelist.net/anime/11",
                                    "https://anilist.co/anime/101",
                                ]
                            },
                            {
                                "sources": [
                                    "https://myanimelist.net/anime/12",
                                    "https://anilist.co/anime/102",
                                ]
                            },
                            {
                                "sources": [
                                    "https://myanimelist.net/anime/13",
                                    "https://anilist.co/anime/103",
                                ]
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            normalize_snapshot(path)
            previous = path.read_bytes()
            normalize_snapshot(path)
            self.assertEqual(previous, path.read_bytes())
            api = root / "api.json"
            api.write_text(
                json.dumps(
                    [
                        project_anilist(
                            {
                                "id": 101,
                                "idMal": 11,
                                "title": {},
                                "siteUrl": "https://anilist.co/anime/101/Some-Title",
                                "externalLinks": [
                                    {"url": "https://www.imdb.com/title/tt1234567/"},
                                    {"url": "https://example.com/player/101"},
                                ],
                            }
                        )
                    ]
                ),
                encoding="utf-8",
            )
            wiki = root / "wiki.json"
            wiki.write_text(
                json.dumps(
                    {
                        "results": {
                            "bindings": [
                                {
                                    "item": {
                                        "value": "http://www.wikidata.org/entity/Q123"
                                    },
                                    "prop": {
                                        "value": "http://www.wikidata.org/prop/direct/P13424"
                                    },
                                    "id": {"value": "19"},
                                    "formatter": {
                                        "value": "https://ani.gamer.com.tw/animeRef.php?sn=$1"
                                    },
                                },
                                {
                                    "item": {
                                        "value": "http://www.wikidata.org/entity/Q123"
                                    },
                                    "prop": {
                                        "value": "http://www.wikidata.org/prop/direct/P13424"
                                    },
                                    "id": {"value": "20"},
                                    "formatter": {
                                        "value": "https://$1.example.com/card"
                                    },
                                },
                                {
                                    "item": {
                                        "value": "http://www.wikidata.org/entity/Q123"
                                    },
                                    "prop": {
                                        "value": "http://www.wikidata.org/prop/direct/P13424"
                                    },
                                    "id": {"value": "21"},
                                    "formatter": {
                                        "value": "https://example.com/card?id=$1&token=secret"
                                    },
                                },
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            db = root / "url.db"
            with closing(sqlite3.connect(db)) as conn:
                create_url_tables(conn)
                write_title_urls(conn, "athanasso", "aod", path)
                write_title_urls(conn, "titles_anilist", "api", api)
                write_title_urls(conn, "wikidata_multi", "wiki", wiki)
                expected = conn.execute(
                    "SELECT * FROM title_urls ORDER BY 1,2,3,4,5,6"
                ).fetchall()
                self.assertEqual(len(expected), 10)
                self.assertEqual(
                    conn.execute("SELECT count(*) FROM url_templates").fetchone()[0], 3
                )
                conn.commit()
                resolver = URLResolver(db)
                self.assertEqual(
                    resolver.url_for("mal", "11"), "https://myanimelist.net/anime/11"
                )
                self.assertEqual(
                    resolver.source_urls("mal"), ["https://myanimelist.net"]
                )
                self.assertEqual(
                    resolver.ids_from_url("https://anilist.co/anime/101/Some-Title"),
                    [{"provider": "anilist", "external_id": "101"}],
                )
                self.assertEqual(
                    resolver.url_for("bahamut", "19"),
                    "https://ani.gamer.com.tw/animeRef.php?sn=19",
                )
                self.assertEqual(
                    resolver.urls("bahamut", "19")[0]["basis"], "formatter"
                )
                self.assertIsNone(resolver.url_for("mal", "999999"))
                self.assertEqual(
                    resolver.ids_from_url("https://myanimelist.net/anime/999999"), []
                )
                self.assertIsNone(resolver.url_for("bahamut", "21"))
                compact_metadata(conn)
                conn.commit()
                self.assertEqual(
                    conn.execute(
                        "SELECT * FROM title_urls ORDER BY 1,2,3,4,5,6"
                    ).fetchall(),
                    expected,
                )
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(), []
                )
                self.assertEqual(
                    conn.execute("PRAGMA integrity_check").fetchone(), ("ok",)
                )
                self.assertEqual(
                    resolver.url_for("mal", "11"), "https://myanimelist.net/anime/11"
                )
                self.assertEqual(
                    resolver.ids_from_url(
                        "https://ani.gamer.com.tw/animeRef.php?sn=19"
                    ),
                    [{"provider": "bahamut", "external_id": "19"}],
                )
            copy = root / "copy.db"
            with closing(sqlite3.connect(copy)) as conn:
                create_url_tables(conn)
                write_title_urls(conn, "athanasso", "aod", None, db)
                self.assertEqual(
                    conn.execute("SELECT count(*) FROM title_urls").fetchone()[0], 6
                )

    def test_no_guessing_or_unsafe_urls(self):
        for url in (
            "javascript:alert(1)",
            "https://user:secret@example.com/anime/1",
            "https://127.0.0.1/anime/1",
            "https://example.com/anime/1?token=secret",
            "https://example.com/player/1",
            "https://example.com/api/anime/1",
            "https://example.com/anime/1#fragment",
            "https://example.com/anime/%2f1",
            "https://example.com/episode/1",
            "https://example.com/redir/1",
        ):
            self.assertIsNone(split_public_url(url), url)
        self.assertIsNone(
            observed_url("mal", "11", "https://myanimelist.net/anime/12", "url")
        )
        self.assertIsNone(
            observed_url(
                "mal", "11", "https://myanimelist.net.evil.com/anime/11", "url"
            )
        )
        self.assertIsNone(
            observed_url(
                "mal", "11", "https://evil.com/myanimelist.net/anime/11", "url"
            )
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "old.db"
            with closing(sqlite3.connect(path)):
                pass
            self.assertIsNone(URLResolver(path).url_for("mal", "11"))

    def test_release_distributions_preserve_urls(self):
        from anime_mapping_db.database import MappingDatabaseBuilder
        from anime_mapping_db.storage.distribution import (
            compact_runtime_database,
            compact_evidence_database,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "titles.json"
            path.write_text(
                json.dumps(
                    {"data": [{"sources": ["https://myanimelist.net/anime/11"]}]}
                ),
                encoding="utf-8",
            )
            with MappingDatabaseBuilder(
                root / "build.db", evidence_path=root / "build-evidence.db"
            ) as builder:
                for conn in (builder.conn, builder.evidence_conn):
                    create_url_tables(conn)
                    write_title_urls(conn, "athanasso", "aod", path)
                    conn.commit()
            compact_runtime_database(root / "build.db", root / "runtime.db")
            compact_evidence_database(root / "build-evidence.db", root / "evidence.db")
            for db in (root / "runtime.db", root / "evidence.db"):
                resolver = URLResolver(db)
                self.assertEqual(
                    resolver.url_for("mal", "11"), "https://myanimelist.net/anime/11"
                )
                self.assertEqual(
                    resolver.ids_from_url("https://myanimelist.net/anime/11"),
                    [{"provider": "mal", "external_id": "11"}],
                )
