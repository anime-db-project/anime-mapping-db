from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors import allanime, animeon
from anime_mapping_db.source_references import write_animeon_references


class NativeCatalogueTests(unittest.TestCase):
    def test_animeon_checkpoint_and_scoped_references(self) -> None:
        ids = ["a" * 24, "b" * 24]
        items = [
            {"id": ids[i], "anime_url": f"test-{i}", "shikimori_id": str(100 + i)}
            for i in range(2)
        ]
        calls = []

        def respond(request):
            calls.append(request.url.path)
            if request.url.path == "/api/anime":
                return httpx.Response(
                    200,
                    json={
                        "page": 1,
                        "total_pages": 1,
                        "total_count": 2,
                        "items": items,
                    },
                )
            item = items[int(request.url.path[-1])]
            return httpx.Response(
                200,
                json={
                    **item,
                    "imdb_id": "tt12343534",
                    "kinopoisk_id": "1381125",
                    "kodik_id": "serial-" + item["shikimori_id"],
                },
            )

        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            first = animeon.fetch_catalogue(
                client, today=date(2026, 11, 28), detail_batch=1
            )
            second = animeon.fetch_catalogue(
                client, previous=first, today=date(2026, 11, 29), detail_batch=1
            )
        self.assertEqual(
            calls,
            ["/api/anime", "/api/anime/test-0", "/api/anime", "/api/anime/test-1"],
        )
        self.assertEqual(second[0]["kodik"], "serial-100")
        self.assertEqual(second[1]["kodik"], "serial-101")
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as conn:
            path = Path(tmp) / "snapshot.json"
            path.write_text(json.dumps(second), encoding="utf-8")
            write_animeon_references(conn, path)
            self.assertEqual(
                conn.execute(
                    "SELECT source_id FROM source_references WHERE target_provider='imdb' "
                    "AND target_id='tt12343534' AND relation_scope='series_or_title' "
                    "ORDER BY source_id"
                ).fetchall(),
                [(ids[0],), (ids[1],)],
            )

    def test_animeon_rejects_detail_identity_mismatch(self) -> None:
        def respond(request):
            item = {"id": "a" * 24, "anime_url": "test-1", "shikimori_id": "101"}
            if request.url.path == "/api/anime":
                return httpx.Response(
                    200,
                    json={
                        "page": 1,
                        "total_pages": 1,
                        "total_count": 1,
                        "items": [item],
                    },
                )
            return httpx.Response(200, json={**item, "shikimori_id": "102"})

        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            self.assertRaises(ValueError),
        ):
            animeon.fetch_catalogue(client, detail_batch=1)

    def test_allanime_pagination_and_duplicate_rejection(self) -> None:
        calls = []
        duplicate = False

        def respond(request):
            data = json.loads(request.content)
            page = data["variables"]["page"]
            calls.append(page)
            start = 0 if page == 1 or duplicate else 50
            rows = [
                {"_id": f"native_{n:04d}", "malId": str(n + 1), "aniListId": str(n + 2)}
                for n in range(start, start + (50 if page == 1 else 1))
            ]
            return httpx.Response(
                200,
                json={"data": {"shows": {"edges": rows, "pageInfo": {"total": 51}}}},
            )

        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            rows = allanime.fetch_catalogue(client)
            self.assertEqual(len(rows), 51)
            self.assertEqual(calls, [1, 2])
            duplicate = True
            with self.assertRaises(ValueError):
                allanime.fetch_catalogue(client)

    def test_invalid_animeon_external_id_does_not_discard_native_title(self) -> None:
        item = {
            "id": "a" * 24,
            "anime_url": "valid-slug",
            "shikimori_id": "unknown",
            "imdb_id": "tt1234567",
            "kinopoisk_id": "-1",
        }
        row = animeon._project(item)
        self.assertIsNone(row["shikimori"])
        self.assertIsNone(row["kinopoisk"])
        self.assertEqual(row["imdb"], "tt1234567")

    def test_allanime_small_catalogue_growth(self) -> None:
        def respond(request):
            page = json.loads(request.content)["variables"]["page"]
            start = 0 if page == 1 else 50
            count = 50 if page == 1 else 2
            return httpx.Response(
                200,
                json={
                    "data": {
                        "shows": {
                            "edges": [
                                {
                                    "_id": f"native_{i:04d}",
                                    "malId": str(i + 1),
                                    "aniListId": None,
                                }
                                for i in range(start, start + count)
                            ],
                            "pageInfo": {"total": 51 if page == 1 else 52},
                        }
                    }
                },
            )

        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            self.assertEqual(len(allanime.fetch_catalogue(client)), 52)
