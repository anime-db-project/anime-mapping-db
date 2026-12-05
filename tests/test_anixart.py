import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.anixart import ORIGIN, project_card, fetch_titles
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    write_catalogue,
)
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import parse_card_id
from anime_mapping_db.work_catalogue import create_work_tables, write_work_catalogue
from anime_mapping_db.work_matching import (
    name_promotions,
    promote_independent_catalogues,
)


def card(native=7, **overrides):
    data = {
        "id": native,
        "title_ru": "Уникальный пример",
        "title_original": "Unique Example",
        "title_alt": "Example Alternative\nUnique Example",
        "year": "2024",
        "category": {"name": "Сериал"},
        "episodes_total": 12,
        "episodes_released": 3,
        "description": "ignored",
    }
    data.update(overrides)
    state = {"release-" + str(native): {"code": 0, "release": data}}
    return (
        '<script id="ng-state" type="application/json">'
        + json.dumps(state)
        + "</script>"
    )


class AnixartTests(unittest.TestCase):
    def test_card_projection(self):
        row = project_card("7", card())
        self.assertEqual(row["id"], "7")
        self.assertEqual(
            row["match_facts"], {"year": "2024", "format": "tv", "episodes": "12"}
        )
        self.assertEqual(
            {n["name"] for n in row["title_names"]},
            {"Уникальный пример", "Unique Example", "Example Alternative"},
        )
        self.assertNotIn("description", row)
        self.assertEqual(parse_card_id(ORIGIN + "/release/7"), ("anixart", "7"))
        self.assertNotIn(
            "episodes", project_card("7", card(episodes_total=0))["match_facts"]
        )
        with self.assertRaises(ValueError):
            project_card("8", card())
        with self.assertRaises(ValueError):
            project_card("7", card(is_deleted=True))

    def test_permission_and_robots(self):
        urls = []

        def handler(req):
            urls.append(str(req.url))
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow: /release/")
            return httpx.Response(200, text=card())

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with patch.dict(
                "os.environ", {"MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED": "0"}
            ):
                with self.assertRaises(ValueError):
                    fetch_titles(client, ORIGIN)
            self.assertEqual(urls, [])
            with patch.dict(
                "os.environ",
                {
                    "MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED": "1",
                    "MAPPINGS_ANIXART_RELEASE_IDS": "7",
                },
            ):
                with self.assertRaises(ValueError):
                    fetch_titles(client, ORIGIN)
            self.assertEqual(urls, [ORIGIN + "/robots.txt"])

    def test_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = MappingSourceSpec(
                "base", "https://example.invalid", "base", True, "fixture"
            )
            source = MappingSourceSpec(
                "Anixart", ORIGIN, "titles_anixart", False, "fixture"
            )
            with MappingDatabaseBuilder(
                root / "stage.db", evidence_path=root / "evidence.db"
            ) as b:
                b.ingest_dataset(
                    base,
                    [
                        MappingRecord(
                            "1", {"mal": ("1",), "anilist": ("101",)}, "base", 95
                        ),
                        MappingRecord(
                            "2", {"mal": ("2",), "anilist": ("102",)}, "base", 95
                        ),
                    ],
                    sha256="base",
                    downloaded_at="2026-01-01",
                )
                b.ingest_dataset(
                    source, [], sha256="source", downloaded_at="2026-01-01"
                )
                b.finalize(built_at="2026-01-01")
                c = b.conn
                create_title_names(c)
                create_catalogue_tables(c)
                create_work_tables(c)

                def add(importer, dataset, row):
                    f = root / "temp.json"
                    f.write_text(json.dumps([row]))
                    write_catalogue(c, importer, dataset, f)
                    write_title_names(c, importer, dataset, f)
                    write_work_catalogue(c, importer, dataset, f)

                native = project_card("7", card())
                add("titles_anixart", "Anixart", native)
                add("titles_mal", "MAL", {**native, "id": "1"})
                add("titles_anilist", "AniList", {**native, "id": "101"})
                datasets = {"Anixart": "titles_anixart"}
                records = name_promotions(c, datasets)
                self.assertEqual(len(records["Anixart"]), 1)
                self.assertEqual(records["Anixart"][0].ids["anixart"], ("7",))

                # Same titles but different year: not a competitor.
                different = {
                    **native,
                    "id": "2",
                    "match_facts": {**native["match_facts"], "year": "2025"},
                }
                add("titles_mal", "MAL", different)
                self.assertEqual(len(name_promotions(c, datasets)["Anixart"]), 1)
                # Same names and metadata in two components: no match.
                c.execute(
                    "UPDATE work_match_facts SET year='2024' WHERE provider='mal' AND external_id='2'"
                )
                self.assertEqual(name_promotions(c, datasets), {})
                c.execute(
                    "DELETE FROM title_names WHERE provider='mal' AND external_id='2'"
                )

                # A second native ID claiming the same group vetoes both.
                add("titles_anixart", "Anixart", project_card("8", card(8)))
                self.assertEqual(name_promotions(c, datasets), {})
                for table in ("title_names", "title_catalogue_ids", "work_match_facts"):
                    c.execute(
                        f"DELETE FROM {table} WHERE provider='anixart' AND external_id='8'"
                    )

                # Missing or contradictory metadata keeps the record independent.
                c.execute(
                    "UPDATE work_match_facts SET episodes='' WHERE provider='anixart'"
                )
                self.assertEqual(name_promotions(c, datasets), {})
                c.execute(
                    "UPDATE work_match_facts SET episodes='12' WHERE provider='anixart'"
                )
                c.execute(
                    "UPDATE work_match_facts SET episodes='13' WHERE provider='mal' AND external_id='1'"
                )
                self.assertEqual(name_promotions(c, datasets), {})
                c.execute(
                    "UPDATE work_match_facts SET episodes='12' WHERE provider='mal' AND external_id='1'"
                )
                self.assertIsNotNone(
                    promote_independent_catalogues(b, built_at="2026-01-01")
                )
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM nodes WHERE provider='anixart'"
                    ).fetchone()[0],
                    1,
                )
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM edges WHERE status='accepted'"
                    ).fetchone()[0],
                    3,
                )

            # Derived evidence must not survive blindly when inputs are copied.
            with MappingDatabaseBuilder(
                root / "next.db", evidence_path=root / "next-evidence.db"
            ) as b:
                b.copy_dataset_from(
                    root / "evidence.db",
                    "Anixart",
                    source_runtime_path=root / "stage.db",
                )
                self.assertEqual(
                    b.evidence_conn.execute("SELECT COUNT(*) FROM records").fetchone()[
                        0
                    ],
                    0,
                )
