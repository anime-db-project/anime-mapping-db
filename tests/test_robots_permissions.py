from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors._public_http import PublicReader, CatalogueReader
from anime_mapping_db.config.robots_permissions import (
    approved_paths,
    permission_key,
    permits_metadata_url,
)
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.pipeline.collection import _due


class RobotsPermissionTests(unittest.TestCase):
    def test_scope_and_independent_permission(self):
        key = permission_key("titles_animeyard")
        env = {key: '["/catalog","/anime/*"]'}
        origin = "https://example.invalid"
        with patch.dict(os.environ, env, clear=True):
            self.assertFalse(
                permits_metadata_url("titles_animeyard", origin, origin + "/catalog")
            )
            os.environ["MAPPINGS_ANIMEYARD_TITLES_PERMISSION_CONFIRMED"] = "1"
            for path in ("/catalog?page=2", "/anime/title"):
                self.assertTrue(
                    permits_metadata_url("titles_animeyard", origin, origin + path)
                )
            for path in (
                "/catalogue",
                "/anime2/title",
                "/admin",
                "/anime/%2e%2e/admin",
            ):
                self.assertFalse(
                    permits_metadata_url("titles_animeyard", origin, origin + path)
                )
            self.assertFalse(
                permits_metadata_url("titles_an1me", origin, origin + "/catalog")
            )
            self.assertFalse(
                permits_metadata_url(
                    "titles_animeyard", origin, "https://other.invalid/catalog"
                )
            )

    def test_reject_invalid_scope(self):
        for value in (
            '["/*"]',
            '["/"]',
            '["https://example.invalid/"]',
            '["/anime/../admin"]',
            "1",
        ):
            with patch.dict(
                os.environ,
                {"MAPPINGS_TIOANIME_ROBOTS_ALLOWED_PATHS": value},
                clear=True,
            ):
                with self.assertRaises(ValueError):
                    approved_paths("tioanime")

    def test_reader_scope_and_http_denial(self):
        for cls in (PublicReader, CatalogueReader):
            calls = []

            def handler(req):
                calls.append(req.url.path)
                if req.url.path == "/robots.txt":
                    return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
                if req.url.path == "/anime/denied":
                    return httpx.Response(403)
                return httpx.Response(200, text="ok")

            with (
                patch.dict(
                    os.environ,
                    {
                        "MAPPINGS_ANIMEYARD_TITLES_PERMISSION_CONFIRMED": "1",
                        "MAPPINGS_ANIMEYARD_ROBOTS_ALLOWED_PATHS": '["/anime/*"]',
                    },
                    clear=True,
                ),
                httpx.Client(transport=httpx.MockTransport(handler)) as client,
                patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            ):
                reader = cls(client, "titles_animeyard", "https://example.invalid")
                reader.get("https://example.invalid/anime/test")
                with self.assertRaises(ValueError):
                    reader.get("https://example.invalid/private")
                with self.assertRaises(httpx.HTTPStatusError):
                    reader.get("https://example.invalid/anime/denied")
            self.assertEqual(calls, ["/robots.txt", "/anime/test", "/anime/denied"])

    def test_changed_scope_makes_source_due(self):
        spec = MappingSourceSpec(
            "fixture",
            "https://example.invalid",
            "tioanime",
            False,
            "fixture",
            collection_interval_hours=168,
        )
        now = datetime(2026, 12, 5, tzinfo=timezone.utc)
        old = {
            "status": "unavailable",
            "last_attempted_at": now.isoformat(),
            "failure": {"reason": "robots_denied"},
        }
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(_due(spec, old, now))
            os.environ["MAPPINGS_TIOANIME_ROBOTS_ALLOWED_PATHS"] = '["/directorio"]'
            self.assertTrue(_due(spec, old, now))
