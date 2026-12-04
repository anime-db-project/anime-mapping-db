from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.anchors import materialize_anchor_index
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.storage.distribution import compact_runtime_database
from anime_mapping_db.storage.modules import create_modules, open_module
from anime_mapping_db.storage.paired_evidence import (
    create_paired_evidence,
    open_evidence,
)
from anime_mapping_db.storage.provenance import create_source_registry
from anime_mapping_db.storage.registry import finalize_registry, retain_evidence_ids
from anime_mapping_db.collectors.title_catalogues import create_catalogue_tables
from anime_mapping_db.title_names import create_title_names
from anime_mapping_db.title_urls import create_url_tables
from anime_mapping_db.manual_urls import load_manual_urls
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.source_references import create_kodik_tables
from anime_mapping_db.storage.portable_exports import Digest, pg_text, specs, batches
from anime_mapping_db.pipeline.release import package_release


class ModularTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stage = self.root / "stage.db"
        self.ev = self.root / "stage-ev.db"
        self.runtime = self.root / "mappings.db"
        self.pair = self.root / "mappings-evidence.db"
        with MappingDatabaseBuilder(self.stage, evidence_path=self.ev) as b:
            for source, records in (
                ("mal-own", [MappingRecord("001", {"mal": ("001",)}, "mal-own", 90)]),
                (
                    "other-dump",
                    [
                        MappingRecord(
                            "r1", {"mal": ("001",), "anilist": ("10",)}, "dump", 95
                        ),
                        MappingRecord("r2", {"mal": ("2", "3")}, "dump", 80),
                    ],
                ),
            ):
                b.ingest_dataset(
                    MappingSourceSpec(
                        source, "https://example.invalid", "test", False, "fixture"
                    ),
                    records,
                    sha256=source,
                    downloaded_at="2026-01-01",
                )
            b.finalize(built_at="2026-01-01")
            c = b.conn
            create_title_names(c)
            create_url_tables(c)
            load_manual_urls(c)
            create_catalogue_tables(c)
            create_identifier_tables(c)
            create_kodik_tables(c)
            c.executemany(
                "INSERT INTO title_names VALUES(?,?,?,?,?,?,?,?)",
                [
                    ("mal", "001", "en", "primary", "One", "one", "mal-own", "title"),
                    (
                        "mal",
                        "009",
                        "ja",
                        "original",
                        "未確認",
                        "未確認",
                        "metadata-only",
                        "title",
                    ),
                ],
            )
            c.execute(
                "INSERT INTO title_catalogue_references VALUES('mal','001','anilist','10','title','other-dump')"
            )
            c.execute(
                "INSERT INTO identifier_aliases VALUES('mal','001','mal','2','current','other-dump')"
            )
            retain_evidence_ids(c, b.evidence_conn)
            finalize_registry(c, runtime=True)
            c.commit()
        materialize_anchor_index(self.stage)
        compact_runtime_database(self.stage, self.runtime)
        create_source_registry(self.runtime, self.ev)
        create_paired_evidence(self.ev, self.runtime, self.pair)

    def test_provenance_singleton_replay_no_new_edges(self):
        with open_evidence(self.pair, self.runtime) as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM edge_evidence").fetchone(), (1,)
            )
            self.assertEqual(
                c.execute(
                    "SELECT dataset,observation_kind FROM identifier_observations WHERE provider='mal' AND external_id='001' ORDER BY dataset"
                ).fetchall(),
                [("mal-own", "identifier_only"), ("other-dump", "mapping_record")],
            )
            self.assertEqual(
                c.execute(
                    "SELECT source_name FROM identifier_provenance WHERE provider='mal' AND external_id='001' ORDER BY 1"
                ).fetchall(),
                [("mal-own",), ("other-dump",)],
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM identifier_only_observations"
                ).fetchone(),
                (3,),
            )
        with MappingDatabaseBuilder(
            self.root / "replay.db", evidence_path=self.root / "replay-ev.db"
        ) as b:
            self.assertEqual(
                b.copy_dataset_from(
                    self.pair, "mal-own", source_runtime_path=self.runtime
                ),
                0,
            )
            self.assertEqual(
                b.copy_dataset_from(
                    self.pair, "other-dump", source_runtime_path=self.runtime
                ),
                1,
            )
            self.assertEqual(b.finalize(built_at="2026-01-02").edges, 1)
            self.assertEqual(
                b.evidence_conn.execute(
                    "SELECT COUNT(*) FROM identifier_only_observations"
                ).fetchone(),
                (3,),
            )

    def test_modules_registry_and_amdb(self):
        out = self.root / "modules"
        manifest = create_modules(self.runtime, out)
        self.assertEqual(
            set(manifest["modules"]),
            {"core", "registry", "names", "urls", "catalogues", "provenance"},
        )
        registry = out / "mappings-registry.db"
        with open_module(out / "mappings-names.db", registry) as c:
            result = c.execute(
                "SELECT n.name,a.anchor_id FROM title_names n JOIN amdb_identities a USING(provider,external_id) ORDER BY n.name"
            ).fetchall()
            self.assertEqual(result[0][0], "One")
            self.assertIsNotNone(result[0][1])
            self.assertEqual(result[1], ("未確認", None))
            with self.assertRaises(sqlite3.OperationalError):
                c.execute("DELETE FROM title_names_grouped")
        with open_module(out / "mappings-urls.db", registry) as c:
            self.assertGreater(
                c.execute(
                    "SELECT COUNT(*) FROM source_links WHERE source='onwave'"
                ).fetchone()[0],
                5,
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM source_link_urls WHERE url='https://onwavedub.org'"
                ).fetchone(),
                (1,),
            )
        with open_evidence(self.pair, self.runtime) as c:
            self.assertGreater(
                c.execute("SELECT COUNT(*) FROM source_links").fetchone()[0], 100
            )
        with open_module(out / "mappings-catalogues.db", registry) as c:
            self.assertEqual(
                c.execute(
                    "SELECT external_id,target_id FROM title_catalogue_references"
                ).fetchall(),
                [("001", "10")],
            )
        with open_module(out / "mappings-provenance.db", registry) as c:
            self.assertEqual(
                c.execute(
                    "SELECT source_name FROM identifier_provenance WHERE provider='mal' AND external_id='001' ORDER BY 1"
                ).fetchall(),
                [("mal-own",), ("other-dump",)],
            )
        bad = self.root / "bad-registry.db"
        shutil.copyfile(registry, bad)
        with closing(sqlite3.connect(bad)) as c:
            c.execute("INSERT INTO metadata VALUES('modified','1')")
            c.commit()
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            with open_module(out / "mappings-names.db", bad):
                pass

    def test_packaging_modules_and_notices(self):
        out = self.root / "release"
        manifest = package_release(
            self.stage,
            self.ev,
            out,
            release_tag="vfixture",
            include_modules=True,
            workers=1,
        )
        for name in ("LICENSE", "DATA_LICENSE.md", "THIRD_PARTY_NOTICES.md"):
            self.assertTrue((out / name).is_file())
            self.assertIn(name, (out / "SHA256SUMS").read_text())
        self.assertEqual(len(manifest["modules"]["modules"]), 6)
        parallel = package_release(
            self.stage,
            self.ev,
            self.root / "parallel-release",
            release_tag="vfixture",
            include_modules=True,
            workers=2,
        )
        self.assertEqual(manifest, parallel)
        self.assertEqual(
            (out / "SHA256SUMS").read_bytes(),
            (self.root / "parallel-release" / "SHA256SUMS").read_bytes(),
        )

        for category in manifest["modules"]["modules"]:
            self.assertTrue((out / f"mappings-{category}.db.zst").is_file())

    def test_export_input_verification(self):
        import json
        from scripts.prepare_export_inputs import prepare
        from scripts.prune_releases import verify_manifest

        out = self.root / "release"
        manifest = package_release(
            self.stage, self.ev, out, release_tag="vfixture", include_modules=True
        )
        release = {
            "tag_name": "vfixture",
            "assets": [
                {
                    "name": a["name"],
                    "state": "uploaded",
                    "size": a["size"],
                    "digest": "sha256:" + a["sha256"],
                }
                for a in manifest["assets"].values()
            ],
        }
        verify_manifest(release, manifest)
        broken = json.loads(json.dumps(manifest))
        del broken["assets"]["license"]
        with self.assertRaisesRegex(RuntimeError, "omits required"):
            verify_manifest(release, broken)
        inputs = self.root / "inputs"
        inputs.mkdir()
        for name in (
            "manifest.json",
            "mappings.db.zst",
            "mappings-evidence.db.zst",
            "LICENSE",
            "DATA_LICENSE.md",
            "THIRD_PARTY_NOTICES.md",
        ):
            shutil.copyfile(out / name, inputs / name)
        license_path = inputs / "LICENSE"
        original = license_path.read_bytes()
        license_path.write_bytes(original + b"tampered")
        with self.assertRaisesRegex(RuntimeError, "License asset verification"):
            prepare(inputs, "vfixture")
        license_path.write_bytes(original)
        prepare(inputs, "vfixture")
        with open_evidence(
            inputs / "mappings-evidence.db", inputs / "mappings.db"
        ) as c:
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM identifier_only_observations"
                ).fetchone(),
                (3,),
            )

    def test_logical_export_types_and_fingerprint(self):
        with (
            closing(sqlite3.connect(self.runtime)) as rt,
            open_evidence(self.pair, self.runtime) as ev,
        ):
            tables = list(specs(rt, ev, "all"))
            self.assertTrue(any(t[2] == "identifier_only_observations" for t in tables))
            self.assertTrue(
                {"source_links", "source_link_evidence"} <= {t[2] for t in tables}
            )
            for _, conn, table, cols in tables:
                for _ in batches(conn, table, cols):
                    pass
        d = Digest()
        d.add([["001", 1, None], ["x", 2, ""]])
        e = Digest()
        e.add([["x", 2, ""], ["001", 1, None]])
        self.assertEqual(d.result(), e.result())
        self.assertEqual(pg_text(None), r"\N")
        self.assertEqual(pg_text(r"\N"), r"\\N")
        self.assertEqual(pg_text("a\tb\nc"), r"a\tb\nc")

    @unittest.skipUnless(
        os.environ.get("MAPPINGS_TEST_PORTABLE_EXPORTS") == "1",
        "requires Docker and pyarrow",
    )
    def test_actual_portable_export_roundtrip(self):
        from anime_mapping_db.storage.portable_exports import export_formats

        result = export_formats(
            self.runtime, self.pair, self.root / "portable", format="both"
        )
        for item in result["exports"].values():
            self.assertEqual(
                item["tables"]["evidence.identifier_only_observations"]["rows"], 3
            )
            self.assertEqual(item["tables"]["runtime.title_names"]["rows"], 2)
            self.assertTrue((self.root / "portable" / item["name"]).is_file())

    def test_inferred_language_packaging_and_module_provenance(self):
        from anime_mapping_db.language_inference import infer_title_languages

        with closing(sqlite3.connect(self.stage)) as c:
            c.execute(
                "UPDATE title_names SET language='und',name='かな',normalized_name='かな' WHERE external_id='009'"
            )
            self.assertEqual(infer_title_languages(c), {"script": 1})
            c.commit()
        output = self.root / "language-release"
        manifest = package_release(
            self.stage, self.ev, output, release_tag="vfixture", include_modules=True
        )
        self.assertEqual(len(manifest["modules"]["modules"]), 6)
        import zstandard

        with (
            (output / "mappings-evidence.db.zst").open("rb") as src,
            (output / "mappings-evidence.db").open("wb") as dst,
        ):
            zstandard.ZstdDecompressor().copy_stream(src, dst)
        with open_evidence(
            output / "mappings-evidence.db", output / "mappings.db"
        ) as c:
            self.assertEqual(
                c.execute(
                    "SELECT language,source_language,source_field,language_basis FROM title_name_language_claims WHERE external_id='009'"
                ).fetchone(),
                ("ja", "und", "title", "script"),
            )
        for name in ("names", "registry"):
            path = output / f"mappings-{name}.db"
            with path.with_suffix(".db.zst").open("rb") as src, path.open("wb") as dst:
                zstandard.ZstdDecompressor().copy_stream(src, dst)
        with open_module(
            output / "mappings-names.db", output / "mappings-registry.db"
        ) as c:
            self.assertEqual(
                c.execute(
                    "SELECT language,source_language,source_field,language_basis FROM title_name_language_claims WHERE external_id='009'"
                ).fetchone(),
                ("ja", "und", "title", "script"),
            )
