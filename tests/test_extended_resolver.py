from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.extended_resolver import ExtendedResolver
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.source_references import create_kodik_tables
from anime_mapping_db.collectors.title_catalogues import project_wikidata
from anime_mapping_db.title_names import create_title_names


class ExtendedResolverTests(unittest.TestCase):
    def test_scoped_kodik_reference_does_not_become_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            with closing(sqlite3.connect(path)) as db:
                create_identifier_tables(db)
                create_kodik_tables(db)
                create_title_names(db)
                db.execute(
                    "INSERT INTO source_references VALUES (?,?,?,?,?)",
                    ("kodik", "serial-1", "mal", "1", "title_reference"),
                )
                db.execute(
                    "INSERT INTO source_references VALUES (?,?,?,?,?)",
                    ("kodik", "serial-1", "kodik_translation", "10", "translation"),
                )
                db.execute(
                    "INSERT INTO identifier_labels VALUES (?,?,?,?)",
                    ("kodik_translation", "10", "Studio", "kodik_translations"),
                )
                db.commit()
            result = ExtendedResolver(path).resolve("mal", "1")
            json.dumps(result)
            self.assertIsNone(result["anchor"])
            self.assertEqual(result["anchor_members"], {})
            objects = {(x["provider"], x["id"]): x for x in result["objects"]}
            self.assertFalse(objects["kodik", "serial-1"]["identity_member"])
            self.assertEqual(
                objects["kodik_translation", "10"]["labels"][0]["label"], "Studio"
            )

    def test_wikidata_explicit_languages(self):
        row = project_wikidata(
            {
                "id": "Q123",
                "labels": {"ja": {"language": "ja", "value": "例"}},
                "aliases": {"ru": [{"language": "ru", "value": "Пример"}]},
                "descriptions": {"en": {"value": "ignored"}},
            }
        )
        self.assertEqual(row["id"], "Q123")
        self.assertEqual({n["language"] for n in row["title_names"]}, {"ja", "ru"})
        self.assertNotIn("descriptions", row)
