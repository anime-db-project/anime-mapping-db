from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from anime_mapping_db.collectors.anizone import az_row
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    write_catalogue,
)
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.work_catalogue import create_work_tables, write_work_catalogue
from anime_mapping_db.work_matching import (
    catalogue_promotions,
    name_promotions,
    promote_independent_catalogues,
)


def native(slug="Abcdef12", **extra):
    return az_row(
        {
            "slug": slug,
            "url": "https://anizone.to/anime/" + slug,
            "main_title": "Unusual test title",
            "title_list": {"1": "Second unique title"},
            "start_year": 2024,
            "type": "TV Series",
            "episode_count": 12,
            "is_ongoing": False,
            **extra,
        }
    )


class NameMatchingScopeTests(unittest.TestCase):
    def test_native_slug_and_incomplete_competitor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = MappingSourceSpec(
                "base", "https://example.invalid", "base", True, "fixture"
            )
            source = MappingSourceSpec(
                "AniZone",
                "https://example.invalid",
                "titles_anizone",
                False,
                "fixture",
                supplemental=True,
            )
            with MappingDatabaseBuilder(
                root / "stage.db", evidence_path=root / "evidence.db"
            ) as b:
                b.ingest_dataset(
                    base,
                    [
                        MappingRecord(
                            "1", {"mal": ("1",), "anilist": ("101",)}, "base", 95
                        )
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
                    f = root / "data.json"
                    f.write_text(json.dumps([row]))
                    write_catalogue(c, importer, dataset, f)
                    write_title_names(c, importer, dataset, f)
                    write_work_catalogue(c, importer, dataset, f)

                row = native()
                add("titles_anizone", "AniZone", row)
                add("titles_mal", "MAL", {**row, "id": "1"})
                add("titles_anilist", "AniList", {**row, "id": "101"})
                datasets = {"AniZone": "titles_anizone"}
                self.assertEqual(
                    name_promotions(c, datasets)["AniZone"][0].ids["anizone"],
                    ("Abcdef12",),
                )
                self.assertNotIn(
                    "episodes", native("Ongoing1", is_ongoing=True)["match_facts"]
                )
                add("titles_anizone", "AniZone", native("Ongoing1", is_ongoing=True))
                self.assertEqual(name_promotions(c, datasets), {})
                c.execute(
                    "UPDATE work_match_facts SET year='2025' WHERE provider='anizone' AND external_id='Ongoing1'"
                )
                self.assertEqual(len(name_promotions(c, datasets)["AniZone"]), 1)
                # A source-side fact contradiction in another dataset vetoes.
                c.execute(
                    "INSERT INTO work_match_facts VALUES('anizone','Abcdef12','2024','tv','13','another')"
                )
                self.assertEqual(name_promotions(c, datasets), {})
                c.execute("DELETE FROM work_match_facts WHERE dataset='another'")
                self.assertIsNotNone(
                    promote_independent_catalogues(b, built_at="2026-01-01")
                )
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM nodes WHERE provider='anizone'"
                    ).fetchone()[0],
                    1,
                )

    def test_independent_explicit_promotions_are_recomputed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = MappingSourceSpec(
                "base", "https://example.invalid", "base", True, "fixture"
            )
            source = MappingSourceSpec(
                "AniZone",
                "https://example.invalid",
                "titles_anizone",
                False,
                "fixture",
                supplemental=True,
            )
            with MappingDatabaseBuilder(
                root / "stage.db", evidence_path=root / "evidence.db"
            ) as b:
                b.ingest_dataset(
                    base,
                    [
                        MappingRecord(
                            "1", {"mal": ("1",), "anilist": ("101",)}, "base", 95
                        )
                    ],
                    sha256="base",
                    downloaded_at="2026-01-01",
                )
                b.ingest_dataset(
                    source, [], sha256="source", downloaded_at="2026-01-01"
                )
                b.finalize(built_at="2026-01-01")
                create_catalogue_tables(b.conn)
                b.conn.executemany(
                    "INSERT INTO title_catalogue_references VALUES(?,?,?,?,?,?)",
                    [
                        (
                            "anizone",
                            "Abcdef12",
                            "mal",
                            "1",
                            "title_reference",
                            "AniZone",
                        ),
                        (
                            "anizone",
                            "Abcdef12",
                            "anilist",
                            "101",
                            "title_reference",
                            "AniZone",
                        ),
                    ],
                )
                self.assertEqual(
                    len(
                        catalogue_promotions(b.conn, {"AniZone": "titles_anizone"})[
                            "AniZone"
                        ]
                    ),
                    2,
                )
                b.append_dataset_records(
                    "AniZone",
                    catalogue_promotions(b.conn, {"AniZone": "titles_anizone"})[
                        "AniZone"
                    ],
                )
                b.finalize(built_at="2026-01-01")
            with MappingDatabaseBuilder(
                root / "next.db", evidence_path=root / "next-evidence.db"
            ) as b:
                b.copy_dataset_from(
                    root / "evidence.db",
                    "AniZone",
                    source_runtime_path=root / "stage.db",
                )
                self.assertEqual(
                    b.evidence_conn.execute("SELECT COUNT(*) FROM records").fetchone()[
                        0
                    ],
                    0,
                )
