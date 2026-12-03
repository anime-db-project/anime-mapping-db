from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.language_inference import infer_title_languages, script_language
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.storage.metadata_storage import (
    compact_metadata,
    compact_name_claims,
)


class LanguageInferenceTests(unittest.TestCase):
    def test_exact_identity_anchor_and_unknowns(self):
        with closing(sqlite3.connect(":memory:")) as c:
            create_title_names(c)
            c.executescript("""
                CREATE TABLE nodes(id INTEGER PRIMARY KEY,provider TEXT,external_id TEXT);
                CREATE TABLE entity_nodes(entity_id INTEGER,node_id INTEGER);
                INSERT INTO nodes VALUES(1,'mal','1'),(2,'anilist','2'),(3,'mal','3');
                INSERT INTO entity_nodes VALUES(1,1),(1,2),(2,3);
            """)
            claims = [
                ("mal", "1", "en", "Title", "official", "title"),
                ("mal", "1", "und", "Title", "dump", "title"),
                ("anilist", "2", "und", "Title", "dump", "title"),
                ("mal", "3", "und", "Title", "dump", "title"),
                ("mal", "1", "und", "呪術廻戦！かな", "dump", "alias"),
                ("mal", "1", "und", "漢字", "dump", "alias"),
                ("mal", "1", "und", "Привет", "dump", "alias"),
                ("mal", "1", "und", "ABC", "dump", "alias"),
                ("mal", "1", "en", "Ambiguous", "one", "title"),
                ("anilist", "2", "ja-Latn", "Ambiguous", "two", "title"),
                ("anilist", "2", "und", "Ambiguous", "dump", "alias"),
                (
                    "anilist",
                    "2",
                    "und",
                    "Yoru no Yatterman",
                    "anime-and-manga/lists",
                    "romaji",
                ),
            ]
            c.executemany(
                "INSERT INTO title_names VALUES(?,?,?,'alias',?,?,?,?)",
                [(p, i, l, n, n.casefold(), d, f) for p, i, l, n, d, f in claims],
            )
            raw = c.execute(
                "SELECT * FROM title_names ORDER BY 1,2,3,4,5,6,7,8"
            ).fetchall()
            counts = infer_title_languages(c)
            self.assertEqual(
                counts, {"identity": 1, "anchor": 1, "script": 1, "field": 1}
            )
            recovered = c.execute(
                "SELECT provider,external_id,source_language,kind,name,normalized_name,dataset,source_field FROM title_name_language_claims ORDER BY 1,2,3,4,5,6,7,8"
            ).fetchall()
            self.assertEqual(recovered, raw)
            self.assertEqual(infer_title_languages(c), counts)
            self.assertEqual(
                c.execute(
                    "SELECT language FROM title_names WHERE provider='mal' AND external_id='3'"
                ).fetchone(),
                ("und",),
            )
            self.assertEqual(
                c.execute(
                    "SELECT language FROM title_names WHERE name='Ambiguous' AND dataset='dump'"
                ).fetchone(),
                ("und",),
            )
            compact_metadata(c)
            compact_name_claims(c)
            self.assertEqual(
                c.execute(
                    "SELECT provider,external_id,source_language,kind,name,normalized_name,dataset,source_field FROM title_name_language_claims ORDER BY 1,2,3,4,5,6,7,8"
                ).fetchall(),
                raw,
            )

    def test_retained_inference_is_recomputed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.db"
            with closing(sqlite3.connect(old)) as c:
                create_title_names(c)
                c.execute(
                    "INSERT INTO title_names VALUES('mal','1','und','primary','かな','かな','fixture','title')"
                )
                infer_title_languages(c)
                c.commit()
            with closing(sqlite3.connect(":memory:")) as c:
                create_title_names(c)
                write_title_names(c, "manami", "fixture", None, old)
                self.assertEqual(
                    c.execute(
                        "SELECT language,source_field FROM title_names"
                    ).fetchone(),
                    ("und", "title"),
                )
                self.assertEqual(infer_title_languages(c), {"script": 1})

    def test_scripts_are_not_guesses_for_shared_alphabets(self):
        for text, expected in [
            ("カナ", "ja"),
            ("漢字", "und"),
            ("Tokyo", "und"),
            ("Русский", "und"),
            ("한글", "ko"),
            ("123", "und"),
            ("カナ한글", "und"),
        ]:
            self.assertEqual(script_language(text), expected)
