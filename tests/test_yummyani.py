from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.yummyani import download_yummyani, fetch_catalog


class YummyAnimeTests(unittest.TestCase):
    def test_projection_and_offset_pagination(self) -> None:
        offsets = []

        def respond(request):
            offset = int(request.url.params["offset"])
            offsets.append(offset)
            self.assertEqual(request.url.params["limit"], "100")
            self.assertEqual(request.url.params["sort"], "id")
            if offset == 2:
                return httpx.Response(200, json={"response": []})
            return httpx.Response(
                200,
                json={
                    "response": [
                        {
                            "anime_id": offset + 1,
                            "anime_url": f"title-{offset + 1}",
                            "remote_ids": {"myanimelist_id": 101 + offset},
                            "description": "discard",
                        }
                    ]
                },
            )

        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            rows = fetch_catalog(client, "https://example.invalid/anime")
        self.assertEqual(offsets, [0, 1, 2])
        self.assertEqual(
            rows[0],
            {"id": "1", "slug": "title-1", "mal": "101", "shikimori": None},
        )

    def test_no_token_means_no_http_request(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict("os.environ", {"MAPPINGS_YUMMYANI_APPLICATION_TOKEN": ""}),
            patch("anime_mapping_db.collectors.yummyani.httpx.Client") as client,
        ):
            with self.assertRaises(ValueError):
                download_yummyani(
                    "https://api.yani.tv/anime",
                    Path(directory) / "snapshot",
                    timeout=5,
                )
            client.assert_not_called()

    def test_detail_projection_and_checkpoint(self) -> None:
        from anime_mapping_db.collectors.crawler_policy import PacedClient, load_policy
        from anime_mapping_db.collectors.yummyani import enrich_titles

        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={
                    "response": {
                        "anime_id": 1,
                        "anime_url": "test",
                        "original": "Original",
                        "other_titles": ["Alias"],
                        "description": "discard",
                    }
                },
            )

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            paced = PacedClient(client, load_policy("yummyani"))
            rows = [{"id": "1", "slug": "test"}]
            enrich_titles(paced, "https://example.invalid/anime", rows, [], 1)
            self.assertEqual(
                {n["name"] for n in rows[0]["title_names"]}, {"Original", "Alias"}
            )
            fresh = [{"id": "1", "slug": "test"}]
            enrich_titles(paced, "https://example.invalid/anime", fresh, rows, 1)
            self.assertEqual(fresh, rows)
            self.assertEqual(len(requests), 1)
