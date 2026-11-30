from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.title_names import (
    TitleNameResolver,
    create_title_names,
    project_names,
    write_title_names,
)


class TitleNameTests(unittest.TestCase):
    def test_native_claims_and_language_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "names.db"
            snapshot = root / "names.json"
            names = project_names(
                {
                    "title": "呪術廻戦",
                    "romaji": "Jujutsu Kaisen",
                    "aliases": ["JJK", "JJK"],
                },
                (
                    ("title", "ja-Jpan", "original"),
                    ("romaji", "ja-Latn", "primary"),
                    ("aliases", "und", "alias"),
                ),
            )
            snapshot.write_text(
                json.dumps([{"id": "native_1", "title_names": names}]), encoding="utf-8"
            )
            with closing(sqlite3.connect(db)) as conn:
                create_title_names(conn)
                write_title_names(conn, "allanime", "fixture", snapshot)
                conn.commit()
            resolver = TitleNameResolver(db)
            self.assertEqual(len(resolver.names("allanime", "native_1")), 3)
            self.assertEqual(
                len(resolver.search("JUJUTSU KAISEN", language="ja-Latn")), 1
            )
            self.assertEqual(resolver.search("Jujutsu Kaisen", language="en"), [])

    def test_aod_aliases_use_explicit_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "names.db"
            snapshot = root / "names.jsonl"
            snapshot.write_text(
                json.dumps(
                    {
                        "title": "Jujutsu Kaisen",
                        "synonyms": ["JJK"],
                        "sources": ["https://myanimelist.net/anime/40748"],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with closing(sqlite3.connect(db)) as conn:
                create_title_names(conn)
                write_title_names(conn, "manami", "aod", snapshot)
                conn.commit()
            resolver = TitleNameResolver(db)
            self.assertEqual(len(resolver.names("mal", "40748")), 2)
            self.assertEqual(resolver.search("jjk")[0]["external_id"], "40748")

    def test_language_aliases_are_aggregated_without_losing_names(self) -> None:
        from anime_mapping_db.config.title_languages import canonical_language

        for raw, expected in {
            "ru-RU": "ru",
            "ru": "ru",
            "de_de": "de",
            "en-US": "en",
            "pt-BR": "pt",
            "es-419": "es",
            "ja-JP": "ja",
            "romaji": "ja-Latn",
            "en_jp": "ja-Latn",
            "x-jat": "ja-Latn",
            "zh-Hans-CN": "zh-Hans",
            "zh-Hant": "zh-Hant",
            "ja-Kana": "ja-Kana",
            "ko-Latn": "ko-Latn",
            "short": "und",
            "short-JA": "und",
            "other": "und",
            "qbn": "und",
            "cmn": "cmn",
            "yue": "yue",
        }.items():
            with self.subTest(raw=raw):
                self.assertEqual(canonical_language(raw), expected)
                self.assertEqual(canonical_language(expected), expected)
        for raw, expected in {
            "al": "sq",
            "bd": "bn",
            "bur": "my",
            "es-CA": "ca",
            "es-GA": "gl",
            "es-PV": "eu",
        }.items():
            self.assertEqual(canonical_language(raw, importer="titles_anidb"), expected)
        self.assertEqual(canonical_language("es-CA", importer="titles_kitsu"), "es")
        self.assertEqual(canonical_language("jp-JP", importer="titles_kitsu"), "ja")
        self.assertEqual(canonical_language("kr-KO", importer="titles_kitsu"), "und")
        self.assertEqual(canonical_language("xh-CN", importer="titles_kitsu"), "und")
        for raw in ("en-AR", "en-CH", "en-CN", "en-IL", "en-KR", "en-TH"):
            self.assertEqual(canonical_language(raw, importer="titles_kitsu"), "und")
        self.assertEqual(canonical_language("en-US", importer="titles_kitsu"), "en")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "new.db"
            old = root / "old.db"
            snapshot = root / "names.json"
            snapshot.write_text(
                json.dumps(
                    [
                        {
                            "id": "1",
                            "title_names": [
                                {
                                    "language": "ru-RU",
                                    "name": "Название",
                                    "kind": "primary",
                                    "field": "titles.ru_ru",
                                },
                                {
                                    "language": "ru",
                                    "name": "Название",
                                    "kind": "primary",
                                    "field": "titles.ru",
                                },
                                {
                                    "language": "ru",
                                    "name": "Другое название",
                                    "kind": "alias",
                                    "field": "titles.ru",
                                },
                                {
                                    "language": "romaji",
                                    "name": "Romaji",
                                    "kind": "primary",
                                    "field": "titles.romaji",
                                },
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            with closing(sqlite3.connect(old)) as conn:
                create_title_names(conn)
                conn.execute(
                    "INSERT INTO title_names VALUES (?,?,?,?,?,?,?,?)",
                    (
                        "kitsu",
                        "2",
                        "ru-RU",
                        "primary",
                        "Старое",
                        "старое",
                        "previous",
                        "titles.ru_ru",
                    ),
                )
                conn.commit()
            with closing(sqlite3.connect(db)) as conn:
                create_title_names(conn)
                write_title_names(conn, "titles_kitsu", "fixture", snapshot)
                write_title_names(conn, "titles_kitsu", "previous", None, old)
                conn.commit()
            resolver = TitleNameResolver(db)
            self.assertEqual(len(resolver.names("kitsu", "1")), 4)
            self.assertEqual(len(resolver.search("Название", language="ru")), 1)
            self.assertEqual(
                resolver.search("Название", language="ru-RU"),
                resolver.search("Название", language="ru"),
            )
            self.assertEqual(
                resolver.search("Старое", language="ru")[0]["external_id"], "2"
            )
            self.assertEqual(
                resolver.search("Romaji", language="ja-Latn")[0]["language"], "ja-Latn"
            )
