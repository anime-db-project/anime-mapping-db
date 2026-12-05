import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors import allanime
from anime_mapping_db.collectors._public_http import applicable_disallows
from anime_mapping_db.collectors.crawler_policy import PacedClient, load_policy
from anime_mapping_db.collectors.onwave import onwave_row
from anime_mapping_db.collectors.tioanime import DIRECTORY, fetch_tioanime
from anime_mapping_db.config import MappingSourceSpec
from anime_mapping_db.pipeline.collection import collect_one, _due
from anime_mapping_db.pipeline.collection_failures import classify_failure


class StabilizationTests(unittest.TestCase):
    def test_onwave_bad_reference_retains_title(self):
        row = onwave_row(
            {"id": 123, "title": "Title", "shikimoriId": "invalid"}, detail=True
        )
        self.assertEqual(row["id"], "123")
        self.assertNotIn("shikimori", row)
        self.assertTrue(row["title_names"])

    def test_robots_wildcard_still_blocks(self):
        rules = applicable_disallows(
            "User-agent: *\nDisallow: */filter/\n", "anime-mapping-db"
        )
        self.assertTrue(any(r.search("/anime/filter/") for r in rules))
        self.assertFalse(any(r.search("/anime/title") for r in rules))

    def test_rate_limit_budget_stops_even_after_recovered_request(self):
        codes = iter([429, 200, 429, 200])

        def handler(req):
            return httpx.Response(next(codes), headers={"Retry-After": "0"})

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            paced = PacedClient(
                client, load_policy("titles_anisearch"), rate_limit_budget=2
            )
            self.assertEqual(paced.get("https://example.invalid/1").status_code, 200)
            with self.assertRaises(httpx.HTTPStatusError):
                paced.get("https://example.invalid/2")
            self.assertEqual(paced.requests, 3)

    def test_allanime_rechecks_boundary_after_shrink(self):
        calls = []

        def handler(req):
            page = json.loads(req.content)["variables"]["page"]
            calls.append(page)
            if page == 1:
                total, ids = 51, range(50)
            elif calls.count(2) == 1:
                total, ids = 50, range(50, 100)
            else:
                total, ids = 50, []
            edges = [
                {"_id": f"native_{n:04d}", "malId": n + 1, "aniListId": None}
                for n in ids
            ]
            return httpx.Response(
                200,
                json={
                    "data": {"shows": {"edges": edges, "pageInfo": {"total": total}}}
                },
            )

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            self.assertEqual(len(allanime.fetch_catalogue(client)), 50)
        self.assertEqual(calls, [1, 2, 2])

    def test_tioanime_small_overlap_deduplicated(self):
        calls = []

        def handler(req):
            calls.append(str(req.url))
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            if req.url.path == "/directorio":
                ids = range(20) if not req.url.query else range(19, 22)
                return httpx.Response(
                    200,
                    text='<a href="/directorio?p=2">2</a>'
                    + "".join(f'<a href="/anime/title-{n}">x</a>' for n in ids),
                )
            return httpx.Response(200, text="<h1>Title</h1>")

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            self.assertEqual(len(fetch_tioanime(client, DIRECTORY)), 22)
        self.assertEqual(len(calls), 25)

    def test_failure_report_sanitizes_and_persists(self):
        request = httpx.Request("GET", "https://example.invalid/?secret=never-publish")
        exc = httpx.HTTPStatusError(
            "never-publish",
            request=request,
            response=httpx.Response(403, request=request),
        )
        self.assertEqual(
            classify_failure(exc),
            {
                "exception": "HTTPStatusError",
                "reason": "access_denied",
                "http_status": 403,
            },
        )
        spec = MappingSourceSpec(
            "fixture", "https://example.invalid", "fixture", False, "fixture"
        )
        with (
            tempfile.TemporaryDirectory() as d,
            patch("anime_mapping_db.pipeline.snapshots._download", side_effect=exc),
        ):
            collect_one(Path(d), spec)
            text = (Path(d) / "collection-report.json").read_text()
            self.assertNotIn("never-publish", text)
            outcome = json.loads(text)["sources"][0]
            self.assertEqual(outcome["status"], "unavailable")
            self.assertEqual(outcome["failure"]["reason"], "access_denied")

    def test_deferred_failure_retries_without_ignoring_denials(self):
        spec = MappingSourceSpec(
            "fixture",
            "https://example.invalid",
            "fixture",
            False,
            "fixture",
            collection_interval_hours=168,
        )
        now = datetime(2026, 12, 5, tzinfo=timezone.utc)
        old = {
            "status": "deferred",
            "last_attempted_at": "2026-12-03T00:00:00+00:00",
            "failure": {"reason": "upstream_error"},
        }
        self.assertTrue(_due(spec, old, now))
        old["failure"]["reason"] = "robots_denied"
        self.assertFalse(_due(spec, old, now))
