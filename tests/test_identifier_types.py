from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

import httpx

from anime_mapping_db import IdentifierResolver
from anime_mapping_db.collectors import animeon
from anime_mapping_db.identifier_types import canonical_alias
from anime_mapping_db.collectors.kodik_materials import fetch_catalogue
from anime_mapping_db.source_references import (
    write_animeon_references,
    write_kodik_references,
)


class TypedIdentifierTests(unittest.TestCase):
    def test_slug_history_and_reuse(self) -> None:
        old = {"id": "a" * 24, "slug": "old", "shikimori": "101"}
        item = {"id": old["id"], "anime_url": "new", "shikimori_id": "101"}

        def response(_request):
            return httpx.Response(
                200,
                json={"page": 1, "total_pages": 1, "total_count": 1, "items": [item]},
            )

        with httpx.Client(transport=httpx.MockTransport(response)) as client:
            rows = animeon.fetch_catalogue(client, previous=[old], detail_batch=0)
        self.assertEqual(rows[0]["slug_aliases"], ["old"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "rows.json"
            db = root / "runtime.db"
            path.write_text(json.dumps(rows), encoding="utf-8")
            with closing(sqlite3.connect(db)) as conn:
                write_animeon_references(conn, path)
                self.assertEqual(
                    canonical_alias(conn, "animeon_slug", "old"), ("animeon", old["id"])
                )
                conn.execute(
                    "INSERT INTO identifier_aliases VALUES (?, ?, ?, ?, ?, ?)",
                    ("animeon_slug", "old", "animeon", "b" * 24, "current", "animeon"),
                )
                self.assertIsNone(canonical_alias(conn, "animeon_slug", "old"))
                conn.commit()
            lookup = IdentifierResolver(db)
            self.assertEqual(
                lookup.canonical("animeon_slug", "new"), ("animeon", old["id"])
            )
            self.assertEqual(len(lookup.aliases("animeon", old["id"])), 2)

    def test_kodik_materials_are_multi_valued_and_labeled(self) -> None:
        items = [
            {
                "id": f"serial-{i}",
                "type": "anime-serial",
                "shikimori_id": "101",
                "translation": {"id": i, "title": f"Studio {i}"},
            }
            for i in (1, 2)
        ]

        def response(request):
            self.assertEqual(request.method, "POST")
            return httpx.Response(200, json={"results": items, "next_page": None})

        with (
            httpx.Client(transport=httpx.MockTransport(response)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            rows = fetch_catalogue(client, "fixture-token")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "rows.json"
            db = root / "runtime.db"
            path.write_text(json.dumps(rows), encoding="utf-8")
            with closing(sqlite3.connect(db)) as conn:
                write_kodik_references(conn, path)
                self.assertFalse(
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='edges'"
                    ).fetchone()
                )
            lookup = IdentifierResolver(db)
            self.assertEqual(
                {x.external_id for x in lookup.related("shikimori", "101")},
                {"serial-1", "serial-2"},
            )
            self.assertEqual(lookup.labels("kodik_translation", "1"), ["Studio 1"])

    def test_compaction_preserves_scoped_tables(self) -> None:
        from anime_mapping_db.database import MappingDatabaseBuilder
        from anime_mapping_db.storage.distribution import (
            compact_evidence_database,
            compact_runtime_database,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "build.db"
            evidence = root / "build-evidence.db"
            row = {
                "id": "a" * 24,
                "slug": "new",
                "slug_aliases": ["old"],
                "shikimori": "101",
                "kodik": "serial-12",
            }
            snapshot = root / "animeon.json"
            snapshot.write_text(json.dumps([row]), encoding="utf-8")
            with MappingDatabaseBuilder(db, evidence_path=evidence) as builder:
                for conn in (builder.conn, builder.evidence_conn):
                    write_animeon_references(conn, snapshot)
            packed_runtime = root / "runtime.db"
            packed_evidence = root / "evidence.db"
            compact_runtime_database(db, packed_runtime)
            compact_evidence_database(evidence, packed_evidence)
            for packed in (packed_runtime, packed_evidence):
                lookup = IdentifierResolver(packed)
                self.assertEqual(
                    lookup.canonical("animeon_slug", "old"), ("animeon", row["id"])
                )
                self.assertEqual(
                    {ref.external_id for ref in lookup.related("animeon", row["id"])},
                    {"101", "serial-12"},
                )
