from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db import AmbiguityResolver, MappingResolver
from anime_mapping_db.ambiguity import (
    AMBIGUITY_PROFILE,
    DATASETS,
    _classify,
    ambiguity_summary,
    build_ambiguity_index,
)
from anime_mapping_db.anchors import AnchorResolver, materialize_anchor_index
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.importers.direct import (
    import_anibridge,
    import_anime_lists,
    import_animap,
)
from anime_mapping_db.pipeline.release import package_release


class AmbiguityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bridge = self.root / "bridge.json"
        self.bridge.write_text(
            json.dumps(
                {
                    "tvdb_show:100:s1": {"mal:10": {"1-12": "1-12"}},
                    "tvdb_show:100:s2": {"mal:11": {"1-12": "1-12"}},
                    "tvdb_show:200:s1": {
                        "mal:20": {"1-12": "1-12"},
                        "mal:21": {"13-24": "1-12"},
                    },
                    "anidb:300:R": {"mal:30": {"1-12": "1-12"}},
                    "anidb:300:S": {"mal:31": {"1": "1"}},
                    "mal:40": {
                        "anilist:41": {"1": "1"},
                        "anilist:42": {"2": "1"},
                    },
                    "mal:50": {
                        "anilist:51": {"1-12": "1-12"},
                        "anilist:52": {"12-24": "1-13"},
                    },
                    "mal:60": {"anilist:61": {"1-12": "1-12"}},
                    "mal:70": {
                        "anilist:71": {"1-": "1-"},
                        "anilist:72": {"13-24": "1-12"},
                    },
                    "tmdb_movie:800": {"mal:80": {"1": "1"}, "mal:81": {"2": "1"}},
                }
            )
        )
        self.xml = self.root / "anime-list.xml"
        self.xml.write_text(
            '<anime-list><anime anidbid="900" tvdbid="901" defaulttvdbseason="1"/>'
            '<anime anidbid="902" tvdbid="901" defaulttvdbseason="2"/></anime-list>'
        )
        self.animap = self.root / "animap.json"
        self.animap.write_text(
            json.dumps(
                {
                    "anime": [
                        {
                            "anidb_id": 910,
                            "tvdb_id": 911,
                            "episodes": [
                                {
                                    "kind": "regular",
                                    "start": 1,
                                    "end": 12,
                                    "tvdb": [{"season": 1}],
                                },
                            ],
                        },
                        {
                            "anidb_id": 912,
                            "tvdb_id": 911,
                            "episodes": [
                                {
                                    "kind": "regular",
                                    "start": 1,
                                    "end": 12,
                                    "tvdb": [{"season": 2}],
                                },
                            ],
                        },
                    ]
                }
            )
        )
        names = list(DATASETS)
        self.sources = {
            names[0]: (self.bridge, import_anibridge),
            names[1]: (self.xml, import_anime_lists),
            names[2]: (self.animap, import_animap),
        }
        self.staged = {
            n: (p, hashlib.sha256(p.read_bytes()).hexdigest())
            for n, (p, _) in self.sources.items()
        }
        self.hashes = {n: sha for n, (_, sha) in self.staged.items()}

    def build(self, path, reverse=False):
        evidence = path.with_name(path.stem + "-evidence.db")
        with MappingDatabaseBuilder(path, evidence_path=evidence) as b:
            specs = list(self.sources.items())
            if reverse:
                specs.reverse()
            for name, (p, reader) in specs:
                b.ingest_dataset(
                    MappingSourceSpec(
                        name, "https://example.invalid", "fixture", True, "fixture"
                    ),
                    reader(p),
                    sha256=self.hashes[name],
                    downloaded_at="2026-01-01",
                )
            b.ingest_dataset(
                MappingSourceSpec(
                    "extra", "https://example.invalid", "fixture", True, "fixture"
                ),
                [
                    MappingRecord(
                        "partial", {"mal": ("60",), "anilist": ("62",)}, "extra", 95
                    ),
                    MappingRecord(
                        "unknown1", {"mal": ("90",), "anilist": ("91",)}, "extra", 95
                    ),
                    MappingRecord(
                        "unknown2", {"mal": ("90",), "anilist": ("92",)}, "extra", 95
                    ),
                ],
                sha256="extra",
                downloaded_at="2026-01-01",
            )
            b.finalize(built_at="2026-01-01")
        materialize_anchor_index(path)
        return evidence

    def test_explicit_scope_without_mutating_identity(self):
        db = self.root / "runtime.db"
        evidence = self.build(db)
        resolver = MappingResolver(db)
        anchor = AnchorResolver(db)
        before = resolver.resolve({"tvdb": "100"})
        before_anchor = anchor.anchor_for({"mal": "10"})
        self.assertNotIn("mal", before)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            originals = {
                t: conn.execute(f"SELECT * FROM {t} ORDER BY 1,2").fetchall()
                for t in ("nodes", "edges", "conflicts", "entities", "entity_nodes")
            }
            summary = build_ambiguity_index(conn, self.staged, self.hashes)
            for t, rows in originals.items():
                self.assertEqual(
                    rows, conn.execute(f"SELECT * FROM {t} ORDER BY 1,2").fetchall()
                )
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(sum(summary["categories"].values()), summary["routes"])
            self.assertEqual(summary["duplicate_node_ids"], 0)
            self.assertIsNone(summary["confirmed_error_count"])
        self.assertEqual(before, resolver.resolve({"tvdb": "100"}))
        self.assertEqual(before_anchor, anchor.anchor_for({"mal": "10"}))
        lookup = AmbiguityResolver(db)
        expected = [
            ("tvdb", "100", "mal", "series_scope"),
            ("tvdb", "200", "mal", "season_split"),
            ("anidb", "300", "mal", "special_scope"),
            ("mal", "40", "anilist", "episode_scope"),
            ("mal", "50", "anilist", "partial_scope"),
            ("mal", "60", "anilist", "partial_scope"),
            ("mal", "70", "anilist", "partial_scope"),
            ("tmdb_movie", "800", "mal", "movie_scope"),
            ("tvdb", "901", "anidb", "series_scope"),
            ("tvdb", "911", "anidb", "series_scope"),
            ("mal", "90", "anilist", "unknown_scope"),
        ]
        for p, i, target, category in expected:
            with self.subTest(p=p, i=i, target=target):
                row = next(
                    r for r in lookup.routes_for(p, i) if r["target_provider"] == target
                )
                self.assertEqual(row["category"], category)
                if i == "60":
                    self.assertEqual(row["covered_candidates"], 1)
                if i == "100":
                    self.assertEqual(
                        row["candidate_evidence"]["10"][0]["source_scope"], "s1"
                    )
                    self.assertEqual(
                        row["candidate_evidence"]["10"][0]["source_ranges"], ["1-12"]
                    )
                if i == "70":
                    self.assertEqual(
                        row["candidate_evidence"]["71"][0]["source_ranges"], []
                    )
        manifest = package_release(
            db, evidence, self.root / "release", release_tag="vfixture"
        )
        self.assertEqual(manifest["ambiguity"], summary)
        self.assertEqual(manifest["storage"]["ambiguity_profile"], AMBIGUITY_PROFILE)
        self.assertEqual(
            AmbiguityResolver(self.root / "release" / "mappings.db").routes_for(
                "tvdb", "100"
            ),
            lookup.routes_for("tvdb", "100"),
        )

    def test_compact_scope_refresh_and_core(self):
        from anime_mapping_db.storage.distribution import compact_runtime_database
        from anime_mapping_db.storage.profiles import create_core_profile
        from anime_mapping_db.title_names import create_title_names

        db = self.root / "stage.db"
        self.build(db)
        with closing(sqlite3.connect(db)) as conn:
            create_title_names(conn)
            conn.execute(
                "INSERT INTO title_names VALUES('mal','10','en','primary','example','example','fixture','title')"
            )
            conn.commit()
            summary = build_ambiguity_index(conn, self.staged, self.hashes)
        expected = AmbiguityResolver(db).routes_for("tvdb", "100")
        compact = self.root / "compact.db"
        compact_runtime_database(db, compact)
        with closing(sqlite3.connect(compact)) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT type FROM sqlite_master WHERE name='ambiguity_scope_claims'"
                ).fetchone(),
                ("view",),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT name,normalized_name,normalized_override FROM metadata_text_dictionary"
                ).fetchone(),
                ("example", "example", None),
            )
        core = self.root / "core.db"
        create_core_profile(compact, core)
        self.assertEqual(AmbiguityResolver(core).routes_for("tvdb", "100"), expected)
        with closing(sqlite3.connect(compact)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(
                build_ambiguity_index(conn, self.staged, self.hashes), summary
            )
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(AmbiguityResolver(compact).routes_for("tvdb", "100"), expected)
        again = self.root / "again.db"
        compact_runtime_database(compact, again)
        self.assertEqual(AmbiguityResolver(again).routes_for("tvdb", "100"), expected)
        with closing(sqlite3.connect(again)) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT type FROM sqlite_master WHERE name='ambiguity_scope_claims'"
                ).fetchone(),
                ("view",),
            )

    def test_retain_only_matching_snapshot_and_remap_node_ids(self):
        old = self.root / "old.db"
        new = self.root / "new.db"
        self.build(old)
        self.build(new, reverse=True)
        with closing(sqlite3.connect(old)) as conn:
            first = build_ambiguity_index(conn, self.staged, self.hashes)
        with closing(sqlite3.connect(new)) as conn:
            self.assertEqual(first, build_ambiguity_index(conn, {}, self.hashes, old))
            self.assertEqual(
                AmbiguityResolver(old).routes_for("tvdb", "100"),
                AmbiguityResolver(new).routes_for("tvdb", "100"),
            )
            changed = {**self.hashes, next(iter(DATASETS)): "different"}
            second = build_ambiguity_index(conn, {}, changed, old)
            self.assertNotIn(next(iter(DATASETS)), second["sources"])
            self.assertGreater(
                second["categories"]["unknown_scope"],
                first["categories"]["unknown_scope"],
            )
            with self.assertRaises(ValueError):
                build_ambiguity_index(conn, self.staged, changed)

    def test_no_classification_from_partial_or_overlapping_ranges(self):
        self.assertEqual(
            _classify("tvdb", {1, 2}, [(1, 1, "s1", ""), (2, 2, "s2", "")])[0],
            "partial_scope",
        )
        self.assertEqual(
            _classify("tvdb", {1, 2}, [(1, 1, "s1", "1-12"), (2, 1, "s1", "12-24")])[0],
            "partial_scope",
        )
        self.assertEqual(
            _classify("tvdb", {1, 2}, [(1, 1, "s1", ""), (2, 1, "s2", "")])[0],
            "series_scope",
        )
        self.assertEqual(_classify("mal", {1, 2}, [])[0], "unknown_scope")

    def test_legacy_summary(self):
        path = self.root / "legacy.db"
        self.build(path)
        with closing(sqlite3.connect(path)) as conn:
            self.assertFalse(ambiguity_summary(conn)["classification_available"])
