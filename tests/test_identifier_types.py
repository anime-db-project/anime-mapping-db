from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db import IdentifierResolver, animeon
from anime_mapping_db.identifier_types import canonical_alias
from anime_mapping_db.kodik_materials import fetch_catalogue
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
            with sqlite3.connect(db) as conn:
                write_animeon_references(conn, path)
                self.assertEqual(canonical_alias(conn, "animeon_slug", "old"), ("animeon", old["id"]))
                conn.execute(
                    "INSERT INTO identifier_aliases VALUES (?, ?, ?, ?, ?, ?)",
                    ("animeon_slug", "old", "animeon", "b" * 24, "current", "animeon"),
                )
                self.assertIsNone(canonical_alias(conn, "animeon_slug", "old"))
            lookup = IdentifierResolver(db)
            self.assertEqual(lookup.canonical("animeon_slug", "new"), ("animeon", old["id"]))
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
            patch("anime_mapping_db.crawler_policy.time.sleep"),
        ):
            rows = fetch_catalogue(client, "fixture-token")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "rows.json"
            db = root / "runtime.db"
            path.write_text(json.dumps(rows), encoding="utf-8")
            with sqlite3.connect(db) as conn:
                write_kodik_references(conn, path)
                self.assertFalse(conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='edges'"
                ).fetchone())
            lookup = IdentifierResolver(db)
            self.assertEqual(
                {x.external_id for x in lookup.related("shikimori", "101")},
                {"serial-1", "serial-2"},
            )
            self.assertEqual(lookup.labels("kodik_translation", "1"), ["Studio 1"])
