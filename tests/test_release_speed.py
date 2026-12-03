from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.database import MappingDatabaseBuilder, MappingRecord
from anime_mapping_db.pipeline.release import package_release


class ProvisionalGraphTests(unittest.TestCase):
    def test_append_only_refresh_matches_canonical_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with MappingDatabaseBuilder(root / "runtime.db") as builder:
                batches = [
                    [MappingRecord("a", {"mal": ("1",), "anilist": ("2",)}, "a", 70)],
                    [MappingRecord("b", {"mal": ("1",), "anilist": ("2",)}, "b", 70)],
                    [
                        MappingRecord("c", {"mal": ("1",), "anilist": ("3",)}, "a", 95),
                        MappingRecord("d", {"anilist": ("2",), "mal": ("4",)}, "a", 95),
                    ],
                    [MappingRecord("e", {"mal": ("1",), "anilist": ("2",)}, "a", 100)],
                    [MappingRecord("f", {"mal": ("99",)}, "a", 80)],
                    [],
                ]
                for index, records in enumerate(batches):
                    spec = MappingSourceSpec(
                        f"fixture-{index}",
                        "https://example.invalid",
                        "test",
                        False,
                        "fixture",
                    )
                    builder.ingest_dataset(
                        spec, records, sha256=str(index), downloaded_at="fixture"
                    )
                    builder.refresh_provisional_graph()
                    before = {
                        table: builder.conn.execute(
                            f"SELECT * FROM {table} ORDER BY 1,2"
                        ).fetchall()
                        for table in ("nodes", "edges", "conflicts")
                    }
                    # Independent full aggregation at each boundary, not just
                    # the final counts. Keep the revision for the next append.
                    builder._materialize_graph()
                    for table, rows in before.items():
                        self.assertEqual(
                            builder.conn.execute(
                                f"SELECT * FROM {table} ORDER BY 1,2"
                            ).fetchall(),
                            rows,
                            (index, table),
                        )
                    with patch.object(
                        builder,
                        "_materialize_graph",
                        side_effect=AssertionError("unchanged graph rebuilt"),
                    ):
                        builder.refresh_provisional_graph()
                self.assertEqual(
                    builder.conn.execute("SELECT COUNT(*) FROM conflicts").fetchone(),
                    (2,),
                )
                stats = builder.finalize(built_at="fixture")
                self.assertEqual(stats.accepted_edges, 3)
                self.assertEqual(stats.conflicts, 2)
                self.assertIsNone(
                    builder.evidence_conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='staging_edge_pair_idx'"
                    ).fetchone()
                )

    def test_parallel_package_exact_assets_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, ev = root / "runtime.db", root / "evidence.db"
            with MappingDatabaseBuilder(rt, evidence_path=ev) as builder:
                builder.ingest_dataset(
                    MappingSourceSpec(
                        "fixture", "https://example.invalid", "test", True, "fixture"
                    ),
                    [MappingRecord("a", {"mal": ("1",), "anilist": ("2",)}, "a", 95)],
                    sha256="test",
                    downloaded_at="fixture",
                )
                builder.finalize(built_at="fixture")
            first = package_release(
                rt, ev, root / "serial", release_tag="vfixture", workers=1
            )
            second = package_release(
                rt, ev, root / "parallel", release_tag="vfixture", workers=2
            )
            self.assertEqual(first, second)
            for name in (
                "manifest.json",
                "SHA256SUMS",
                *(a["name"] for a in first["assets"].values()),
            ):
                self.assertEqual(
                    (root / "serial" / name).read_bytes(),
                    (root / "parallel" / name).read_bytes(),
                    name,
                )
            with patch(
                "anime_mapping_db.pipeline.release._write_text_exports",
                side_effect=RuntimeError("test worker failure"),
            ):
                with self.assertRaisesRegex(RuntimeError, "test worker failure"):
                    package_release(
                        rt, ev, root / "failed", release_tag="vfixture", workers=2
                    )
            self.assertFalse((root / "failed" / "manifest.json").exists())
            self.assertFalse((root / "failed" / "SHA256SUMS").exists())
