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
