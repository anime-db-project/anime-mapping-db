from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from anime_mapping_db.anchors import materialize_anchor_index
from anime_mapping_db.collectors.anilist import project_anilist
from anime_mapping_db.collectors.bangumi import (
    project_archive_structure,
    project_bangumi,
)
from anime_mapping_db.collectors.dublyazhnaya_telegram import (
    flat_file_record,
    merge_flat,
)
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    write_catalogue,
)
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.collectors.kodik import create_kodik_tables
from anime_mapping_db.manual_urls import load_manual_urls
from anime_mapping_db.storage.distribution import compact_runtime_database
from anime_mapping_db.storage.modules import create_modules, open_module
from anime_mapping_db.storage.paired_evidence import (
    create_paired_evidence,
    open_evidence,
)
from anime_mapping_db.storage.portable_exports import specs, batches
from anime_mapping_db.storage.registry import finalize_registry, retain_evidence_ids
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import URLResolver, create_url_tables
from anime_mapping_db.work_catalogue import (
    WorkResolver,
    add_resource,
    create_work_tables,
    create_work_views,
    import_existing_structure,
    related,
    write_work_catalogue,
)
from anime_mapping_db.work_matching import (
    catalogue_promotions,
    promote_independent_catalogues,
)


def spec(name):
    return MappingSourceSpec(name, "https://example.invalid", name, False, "fixture")


class WorkCatalogueTests(unittest.TestCase):
    def test_bangumi_archive_filters_and_preserves_ordinals(self):
        rows = {
            str(i): project_bangumi({"id": i, "name": f"Anime {i}"}) for i in (100, 101)
        }
        mem = io.BytesIO()
        with zipfile.ZipFile(mem, "w") as z:
            episodes = [
                {
                    "id": 555,
                    "subject_id": 100,
                    "type": 0,
                    "sort": 1.5,
                    "name": "Episode",
                },
                {
                    "id": 556,
                    "subject_id": 100,
                    "type": 1,
                    "sort": 0,
                    "name_cn": "特别篇",
                },
                {
                    "id": 557,
                    "subject_id": 999,
                    "type": 0,
                    "sort": 1,
                    "name": "Non-anime",
                },
            ]
            z.writestr("episode.jsonlines", "\n".join(map(json.dumps, episodes)))
            z.writestr(
                "subject-relations.jsonlines",
                json.dumps(
                    {
                        "subject_id": 100,
                        "related_subject_id": 101,
                        "relation_type": 11,
                    }
                ),
            )
        with zipfile.ZipFile(mem) as z:
            project_archive_structure(z, rows)
        rel = rows["100"]["work_relations"]
        self.assertEqual(
            [(r["id"], r["relation"], r.get("position")) for r in rel],
            [
                ("555", "has_episode", "1.5"),
                ("556", "has_special", "0"),
                ("101", "bangumi_relation_11", None),
            ],
        )
        self.assertEqual(rel[0]["names"][0]["name"], "Episode")

    def test_anilist_resources_and_relationships(self):
        row = project_anilist(
            {
                "id": 1,
                "title": {"romaji": "Example"},
                "startDate": {"year": 2024},
                "format": "TV",
                "episodes": 12,
                "relations": {
                    "edges": [
                        {"relationType": "SEQUEL", "node": {"id": 2, "type": "ANIME"}},
                        {
                            "relationType": "ADAPTATION",
                            "node": {"id": 3, "type": "MANGA"},
                        },
                    ]
                },
                "externalLinks": [
                    {
                        "url": "https://official.example.org",
                        "site": "Official Site",
                        "type": "INFO",
                    },
                    {
                        "url": "https://example.org/player/1",
                        "site": "Official Site",
                        "type": "INFO",
                    },
                    {
                        "url": "https://example.org/watch/1",
                        "site": "Streaming",
                        "type": "STREAMING",
                    },
                ],
            }
        )
        self.assertEqual(
            row["match_facts"], {"year": "2024", "format": "tv", "episodes": "12"}
        )
        self.assertEqual(row["work_relations"][0]["id"], "2")
        self.assertEqual(len(row["work_relations"]), 1)
        self.assertEqual(len(row["work_links"]), 1)

    def test_telegram_positions_remain_message_references(self):
        first = flat_file_record(100, 10, "[DUB] Example - S02E03.mkv")
        second = flat_file_record(100, 11, "[DUB] Example - S02E04.mkv")
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        rows = merge_flat([first], [second])
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [x["position"] for x in rows[0]["work_relations"]], ["S2E3", "S2E4"]
        )
        self.assertTrue(
            all(x["relation"] == "has_message" for x in rows[0]["work_relations"])
        )

    def test_native_works_compact_modules_and_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage.db"
            ev = root / "evidence.db"
            full = root / "full.db"
            with MappingDatabaseBuilder(stage, evidence_path=ev) as builder:
                builder.ingest_dataset(
                    spec("base"),
                    [
                        MappingRecord(
                            "one",
                            {
                                "mal": ("1",),
                                "anilist": ("101",),
                                "animeon": ("a" * 24,),
                            },
                            "base",
                            95,
                        ),
                        MappingRecord(
                            "two",
                            {
                                "mal": ("2",),
                                "anilist": ("102",),
                                "animeon": ("b" * 24,),
                            },
                            "base",
                            95,
                        ),
                    ],
                    sha256="base",
                    downloaded_at="2026-01-01",
                )
                builder.ingest_dataset(
                    spec("catalogue"),
                    [],
                    sha256="catalogue",
                    downloaded_at="2026-01-01",
                )
                builder.finalize(built_at="2026-01-01")
                c = builder.conn
                create_title_names(c)
                create_url_tables(c)
                create_catalogue_tables(c)
                create_identifier_tables(c)
                create_kodik_tables(c)
                create_work_tables(c)
                load_manual_urls(c)
                rows = [
                    {
                        "id": "101",
                        "title_names": [
                            {
                                "name": "Unique Example",
                                "language": "en",
                                "kind": "primary",
                                "field": "title",
                            },
                            {
                                "name": "固有の作品",
                                "language": "ja",
                                "kind": "original",
                                "field": "native",
                            },
                        ],
                        "match_facts": {
                            "year": "2024",
                            "format": "tv",
                            "episodes": "12",
                        },
                    },
                    {"id": "102", "title_names": []},
                ]
                related(rows[0], "anilist", "102", "sequel", "relations.edges")
                add_resource(
                    rows[0],
                    "https://official.example.org",
                    "official_website",
                    "externalLinks.url",
                )
                for importer, data in [
                    ("titles_anilist", rows),
                    (
                        "titles_mal",
                        [
                            {
                                "id": "9",
                                "title_names": rows[0]["title_names"],
                                "match_facts": rows[0]["match_facts"],
                            },
                        ],
                    ),
                    (
                        "titles_bangumi",
                        [
                            {
                                "id": "200",
                                "title_names": [],
                                "work_relations": [
                                    {
                                        "provider": "bangumi_episode",
                                        "id": "777",
                                        "relation": "has_episode",
                                        "position": "1.5",
                                        "field": "episode.type.0",
                                        "names": [
                                            {
                                                "name": "Episode 1.5",
                                                "language": "en",
                                                "kind": "primary",
                                                "field": "name",
                                            }
                                        ],
                                    },
                                ],
                            },
                        ],
                    ),
                ]:
                    f = root / (importer + ".json")
                    f.write_text(json.dumps(data))
                    write_catalogue(c, importer, importer, f)
                    write_title_names(c, importer, importer, f)
                    write_work_catalogue(c, importer, importer, f)
                c.executemany(
                    "INSERT INTO source_references VALUES(?,?,?,?,?)",
                    [
                        (
                            "animeon",
                            "a" * 24,
                            "animeon_franchise",
                            "c" * 24,
                            "franchise",
                        ),
                        (
                            "animeon",
                            "b" * 24,
                            "animeon_franchise",
                            "c" * 24,
                            "franchise",
                        ),
                    ],
                )
                # One safe candidate, competing candidates, wrong scope and a contradictory pair.
                refs = [
                    ("animezone", "one", "mal", "1", "title_reference", "catalogue"),
                    (
                        "animezone",
                        "one",
                        "anilist",
                        "101",
                        "title_reference",
                        "catalogue",
                    ),
                    ("animeyard", "other", "mal", "2", "title_reference", "catalogue"),
                    (
                        "animeyard",
                        "other",
                        "anilist",
                        "102",
                        "title_reference",
                        "catalogue",
                    ),
                    (
                        "animeyard",
                        "competitor",
                        "mal",
                        "2",
                        "title_reference",
                        "catalogue",
                    ),
                    ("onwave", "7", "mal", "1", "title_reference", "catalogue"),
                    ("onwave", "7", "anilist", "102", "title_reference", "catalogue"),
                    (
                        "bsto_season",
                        "x?s=1",
                        "mal",
                        "1",
                        "title_reference",
                        "catalogue",
                    ),
                    (
                        "bsto_season",
                        "x?s=1",
                        "anilist",
                        "101",
                        "title_reference",
                        "catalogue",
                    ),
                ]
                c.executemany(
                    "INSERT INTO title_catalogue_references VALUES(?,?,?,?,?,?)", refs
                )
                import_existing_structure(c)
                retain_evidence_ids(c, builder.evidence_conn)
                finalize_registry(c, runtime=True)
                proposals = catalogue_promotions(c, {"catalogue": "catalogue"})
                self.assertEqual(len(proposals["catalogue"]), 2)
                self.assertTrue(
                    all("animezone" in r.ids for r in proposals["catalogue"])
                )
                self.assertIsNotNone(
                    promote_independent_catalogues(builder, built_at="2026-01-01")
                )
                retain_evidence_ids(c, builder.evidence_conn)
                finalize_registry(c, runtime=True)
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM nodes WHERE provider='bangumi_episode'"
                    ).fetchone()[0],
                    0,
                )
                c.commit()
            materialize_anchor_index(stage, force=True)
            with closing(sqlite3.connect(stage)) as c:
                create_work_views(c)
                from anime_mapping_db.franchise_groups import (
                    materialize_franchise_groups,
                    create_franchise_group_views,
                )

                materialize_franchise_groups(c)
                create_franchise_group_views(c)
                c.commit()
            compact_runtime_database(stage, full)
            for db in (stage, full):
                r = WorkResolver(db)
                f = r.franchises_for("mal", "1")[0]["franchise_key"]
                self.assertEqual(len(r.franchise_members(f)), 2)
                self.assertEqual(
                    len({x["anchor_id"] for x in r.franchise_members(f)}), 2
                )
                self.assertEqual(
                    r.relations("bangumi", "200", relation="has_episode")[0][
                        "target_id"
                    ],
                    "777",
                )
                self.assertEqual(
                    r.names("bangumi_episode", "777")[0]["name"], "Episode 1.5"
                )
                with closing(sqlite3.connect(db)) as c:
                    self.assertEqual(
                        c.execute(
                            "SELECT COUNT(*) FROM title_names WHERE provider='bangumi_episode'"
                        ).fetchone()[0],
                        0,
                    )
                self.assertIsNone(r.relations("bangumi", "200")[0]["anchor_id"])
                self.assertEqual(
                    r.resources("anilist", "101")[0]["url"],
                    "https://official.example.org",
                )
                self.assertEqual(
                    r.unmatched("bangumi_episode"),
                    [{"provider": "bangumi_episode", "external_id": "777"}],
                )
                self.assertEqual(r.formats("mal", "9")[0]["format"], "tv")
                candidates = r.candidates("mal", "9")
                self.assertIn("101", {item["external_id"] for item in candidates})
                self.assertTrue(
                    all(item["reason"] == "exact_shared_names" for item in candidates)
                )
                self.assertTrue(
                    all(
                        not {"year", "format", "episodes"} & item.keys()
                        for item in candidates
                    )
                )
                with closing(sqlite3.connect(db)) as c:
                    self.assertFalse(
                        c.execute(
                            "SELECT name FROM sqlite_master WHERE name LIKE '%work_match_fact%' OR name='metadata_work_fact_dictionary'"
                        ).fetchall()
                    )
                self.assertEqual(
                    URLResolver(db).url_for("bangumi_episode", "777"),
                    "https://bgm.tv/ep/777",
                )
                with closing(sqlite3.connect(db)) as c:
                    self.assertEqual(
                        c.execute("PRAGMA foreign_key_check").fetchall(), []
                    )
                    self.assertIsNotNone(
                        c.execute(
                            "SELECT 1 FROM nodes WHERE provider='animezone' AND external_id='one'"
                        ).fetchone()
                    )
                    self.assertIsNone(
                        c.execute(
                            "SELECT 1 FROM nodes WHERE provider='animeyard'"
                        ).fetchone()
                    )
            pair = root / "pair.db"
            create_paired_evidence(ev, full, pair)
            with open_evidence(pair, full) as c:
                self.assertGreater(
                    c.execute("SELECT COUNT(*) FROM work_formats").fetchone()[0], 0
                )
                self.assertIsNone(
                    c.execute(
                        "SELECT name FROM sqlite_temp_master WHERE name='work_match_facts'"
                    ).fetchone()
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM franchise_members").fetchone()[0], 2
                )
                self.assertEqual(
                    c.execute(
                        "SELECT name FROM work_entity_names WHERE provider='bangumi_episode'"
                    ).fetchone()[0],
                    "Episode 1.5",
                )
            with (
                closing(sqlite3.connect(full)) as rt,
                closing(sqlite3.connect(ev)) as evidence,
            ):
                exports = list(specs(rt, evidence, "works"))
                self.assertIn("work_relation_claims", {item[2] for item in exports})
                self.assertIn("work_formats", {item[2] for item in exports})
                self.assertNotIn("work_match_facts", {item[2] for item in exports})
                for _, conn, table, columns in exports:
                    list(batches(conn, table, columns))
            with closing(sqlite3.connect(full)) as c:
                anchor = c.execute(
                    "SELECT anchor_id FROM franchise_members WHERE provider='animeon' AND anchor_id IS NOT NULL LIMIT 1"
                ).fetchone()[0]
            self.assertTrue(
                WorkResolver(full).relations_for_amdb(
                    anchor, relation="has_member", incoming=True
                )
            )
            manifest = create_modules(full, root / "modules")
            self.assertIn("works", manifest["modules"])
            r = WorkResolver(full)
            key = r.franchises_for("mal", "1")[0]["franchise_key"]
            group = r.franchise_group(key)
            self.assertTrue(group.startswith("amfr:"))
            self.assertEqual(len(r.group_members(group)), 2)

            with open_module(
                root / "modules/mappings-works.db",
                root / "modules/mappings-registry.db",
            ) as c:
                self.assertGreater(
                    c.execute("SELECT COUNT(*) FROM work_formats").fetchone()[0], 0
                )
                self.assertIsNone(
                    c.execute(
                        "SELECT name FROM sqlite_temp_master WHERE name='work_match_facts'"
                    ).fetchone()
                )
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM franchise_members").fetchone()[0], 2
                )
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM work_relation_claims WHERE relation='has_episode'"
                    ).fetchone()[0],
                    1,
                )
            with open_module(
                root / "modules/mappings-provenance.db",
                root / "modules/mappings-registry.db",
            ) as c:
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM unmatched_catalogue WHERE provider='bangumi_episode'"
                    ).fetchone()[0],
                    1,
                )
