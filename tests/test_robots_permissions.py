from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors._public_http import CatalogueReader, PublicReader
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.config.robots_permissions import (
    ROUTES,
    approved_paths,
    permission_key,
    permits_metadata_url,
)
from anime_mapping_db.pipeline.collection import _due


class RobotsPermissionTests(unittest.TestCase):
    def test_scope_and_independent_permission(self):
        importer = "titles_frixysubs"
        key = permission_key(importer)
        origin = "https://frixysubs.pl"
        with patch.dict(os.environ, {key: "1"}, clear=True):
            self.assertFalse(
                permits_metadata_url(importer, origin, origin + "/anime/title")
            )
            os.environ["MAPPINGS_FRIXYSUBS_TITLES_PERMISSION_CONFIRMED"] = "1"
            for path in ("/FrixySubsAnime-sitemap.xml.gz", "/anime/title"):
                self.assertTrue(permits_metadata_url(importer, origin, origin + path))
            for path in (
                "/",
                "/anime2/title",
                "/admin",
                "/anime/%2e%2e/admin",
                "/anime/title/episode/1",
            ):
                self.assertFalse(permits_metadata_url(importer, origin, origin + path))
            self.assertFalse(
                permits_metadata_url("titles_an1me", origin, origin + "/anime/title")
            )
            self.assertFalse(
                permits_metadata_url(
                    importer, origin, "https://other.invalid/anime/title"
                )
            )
            self.assertFalse(
                permits_metadata_url(
                    importer,
                    "https://other.invalid",
                    "https://other.invalid/anime/title",
                )
            )

    def test_only_exact_confirmation_and_no_legacy_upgrade(self):
        for value in ("", "0", "true", '["/directorio"]'):
            with patch.dict(
                os.environ,
                {
                    "MAPPINGS_TIOANIME_ROBOTS_PERMISSION_CONFIRMED": value,
                    "MAPPINGS_TIOANIME_ROBOTS_ALLOWED_PATHS": '["/directorio"]',
                },
                clear=True,
            ):
                self.assertFalse(approved_paths("tioanime"))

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
                        "MAPPINGS_FRIXYSUBS_TITLES_PERMISSION_CONFIRMED": "1",
                        "MAPPINGS_FRIXYSUBS_ROBOTS_PERMISSION_CONFIRMED": "1",
                    },
                    clear=True,
                ),
                httpx.Client(transport=httpx.MockTransport(handler)) as client,
                patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            ):
                reader = cls(client, "titles_frixysubs", "https://frixysubs.pl")
                reader.get("https://frixysubs.pl/anime/test")
                with self.assertRaises(ValueError):
                    reader.get("https://frixysubs.pl/private")
                with self.assertRaises(httpx.HTTPStatusError):
                    reader.get("https://frixysubs.pl/anime/denied")
            self.assertEqual(calls, ["/robots.txt", "/anime/test", "/anime/denied"])

    def test_changed_scope_makes_source_due(self):
        spec = MappingSourceSpec(
            "fixture",
            "https://tioanime.com/directorio",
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
            os.environ["MAPPINGS_TIOANIME_ROBOTS_PERMISSION_CONFIRMED"] = "1"
            self.assertTrue(_due(spec, old, now))

    def test_every_registered_source_has_both_workflow_variables(self):
        for filename in ("collect-sources.yml", "release.yml"):
            text = (
                Path(__file__).resolve().parents[1] / ".github/workflows" / filename
            ).read_text()
            for importer in ROUTES:
                self.assertIn(permission_key(importer) + ":", text)
            self.assertNotIn("_ROBOTS_ALLOWED_PATHS", text)

    def test_tsukuyomi_fixed_route_and_params(self):
        with patch.dict(
            os.environ,
            {
                "MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED": "1",
                "MAPPINGS_TSUKUYOMI_ROBOTS_PERMISSION_CONFIRMED": "1",
            },
            clear=True,
        ):
            origin = "https://tsukuyomi.tv"
            self.assertTrue(
                permits_metadata_url(
                    "titles_tsukuyomi",
                    origin,
                    origin + "/api/library/media/browse?page=1&perPage=50&sort=title",
                )
            )
            self.assertFalse(
                permits_metadata_url(
                    "titles_tsukuyomi",
                    origin,
                    origin + "/api/library/media/browse?unapproved=1",
                )
            )
            self.assertFalse(
                permits_metadata_url(
                    "titles_tsukuyomi", origin, origin + "/api/library/media/play"
                )
            )
