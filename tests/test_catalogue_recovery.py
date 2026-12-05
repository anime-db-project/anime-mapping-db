from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors import hikka, onwave, simkl, tmdb, tsukuyomi, voiranime
from anime_mapping_db.pipeline.collection_failures import PartialCatalogue


ROBOTS = "User-agent: *\nDisallow:\n"


def ts_item(n):
    return {
        "type": "ANIME",
        "slug": f"title-{n:06d}",
        "id": n,
        "idMal": n,
        "title": {"english": f"Title {n}"},
    }


def ts_page(page, size, total, ids):
    return {
        "data": {
            "Page": {
                "pageInfo": {
                    "currentPage": page,
                    "perPage": size,
                    "total": total,
                    "lastPage": (total + size - 1) // size,
                    "hasNextPage": page < (total + size - 1) // size,
                },
                "media": [ts_item(n) for n in ids],
            }
        }
    }


def directory(page, last=3, suffix=""):
    result = f'<a href="/anime/title-{page}{suffix}/">Title</a>'
    if page < last:
        result += f'<link rel="next" href="/liste-danimes/page/{page + 1}/">'
    return result


class CatalogueRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.pace = patch("anime_mapping_db.collectors.crawler_policy.time.sleep")
        self.pace.start()
        self.addCleanup(self.pace.stop)

    def test_voiranime_resumes_verified_boundary(self):
        calls = []

        def handler(req):
            path = req.url.path
            calls.append(path)
            if path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if path.startswith("/anime/"):
                return httpx.Response(200, text="<h1>Title</h1>")
            n = voiranime.page_number(str(req.url))
            self.assertIsNotNone(n)
            return httpx.Response(200, text=directory(n))

        with (
            patch("anime_mapping_db.collectors.voiranime._PAGE_BUDGET", 2),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            voiranime.fetch_titles(client, voiranime.DIRECTORY)
        self.assertEqual(partial.exception.failure["reason"], "request_budget")
        old = partial.exception.rows
        self.assertEqual({r["id"] for r in old}, {"title-1", "title-2"})
        self.assertEqual(
            [
                r[voiranime._CHECKPOINT]["page"]
                for r in old
                if voiranime._CHECKPOINT in r
            ],
            [2],
        )
        calls.clear()
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rows = voiranime.fetch_titles(client, voiranime.DIRECTORY, old)
        self.assertEqual(
            calls[:3],
            ["/robots.txt", "/liste-danimes/page/2/", "/liste-danimes/page/3/"],
        )
        self.assertEqual({r["id"] for r in rows}, {"title-1", "title-2", "title-3"})
        self.assertFalse(any(voiranime._CHECKPOINT in r for r in rows))

    def test_voiranime_restarts_if_boundary_changes(self):
        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if req.url.path.startswith("/anime/"):
                return httpx.Response(200, text="<h1>Title</h1>")
            return httpx.Response(
                200, text=directory(voiranime.page_number(str(req.url)))
            )

        with (
            patch("anime_mapping_db.collectors.voiranime._PAGE_BUDGET", 2),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            voiranime.fetch_titles(client, voiranime.DIRECTORY)
        calls = []

        def shifted(req):
            calls.append(req.url.path)
            if req.url.path == "/liste-danimes/page/2/":
                return httpx.Response(200, text=directory(2, suffix="-new"))
            return handler(req)

        with httpx.Client(transport=httpx.MockTransport(shifted)) as client:
            rows = voiranime.fetch_titles(
                client, voiranime.DIRECTORY, partial.exception.rows
            )
        self.assertEqual(
            calls[:3], ["/robots.txt", "/liste-danimes/page/2/", "/liste-danimes/"]
        )
        self.assertEqual(
            {r["id"] for r in rows}, {"title-1", "title-2", "title-2-new", "title-3"}
        )

    def test_voiranime_rejects_nonconsecutive_and_foreign_next(self):
        for href in (
            "https://other.invalid/liste-danimes/page/2/",
            "/liste-danimes/page/3/",
        ):
            calls = []

            def handler(req):
                calls.append(str(req.url))
                if req.url.path == "/robots.txt":
                    return httpx.Response(200, text=ROBOTS)
                return httpx.Response(
                    200,
                    text=f'<a href="/anime/title/">Title</a><link rel="next" href="{href}">',
                )

            with (
                httpx.Client(transport=httpx.MockTransport(handler)) as client,
                self.assertRaisesRegex(RuntimeError, "pagination_invalid"),
            ):
                voiranime.fetch_titles(client, voiranime.DIRECTORY)
            self.assertEqual(len(calls), 2)

    def test_voiranime_transient_failure_retains_first_page_no_details(self):
        calls = []

        def handler(req):
            calls.append(req.url.path)
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if req.url.path == "/liste-danimes/":
                return httpx.Response(200, text=directory(1))
            return httpx.Response(429, headers={"Retry-After": "0"})

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            voiranime.fetch_titles(client, voiranime.DIRECTORY)
        self.assertEqual(partial.exception.failure["reason"], "rate_limited")
        self.assertEqual([r["id"] for r in partial.exception.rows], ["title-1"])
        self.assertFalse(any(p.startswith("/anime/") for p in calls))

    def test_tsukuyomi_splits_only_oversized_logical_page(self):
        calls = []

        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            p = int(req.url.params["page"])
            size = int(req.url.params["perPage"])
            calls.append((p, size))
            if (p, size) == (2, 50):
                return httpx.Response(200, content=b"x" * 10_000_001)
            ids = {(1, 50): [1], (3, 25): [2], (4, 25): [3], (3, 50): [4]}[(p, size)]
            return httpx.Response(200, json=ts_page(p, size, 101, ids))

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rows = tsukuyomi.fetch_tsukuyomi(client, tsukuyomi.TS_BROWSE)
        self.assertEqual(calls, [(1, 50), (2, 50), (3, 25), (4, 25), (3, 50)])
        self.assertEqual(
            [r["id"] for r in rows], ["000001", "000002", "000003", "000004"]
        )

    def test_tsukuyomi_unsupported_size_retains_verified_prior_pages(self):
        calls = []

        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            p = int(req.url.params["page"])
            size = int(req.url.params["perPage"])
            calls.append((p, size))
            if (p, size) == (1, 50):
                return httpx.Response(200, json=ts_page(p, size, 101, [1]))
            if size == 50:
                return httpx.Response(200, content=b"x" * 10_000_001)
            return httpx.Response(400)

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            tsukuyomi.fetch_tsukuyomi(
                client, tsukuyomi.TS_BROWSE, [tsukuyomi.ts_row(ts_item(9))]
            )
        self.assertEqual(partial.exception.failure["reason"], "page_size_unsupported")
        self.assertEqual(
            {r["id"] for r in partial.exception.rows}, {"000001", "000009"}
        )
        self.assertEqual(calls, [(1, 50), (2, 50), (3, 25)])

    def test_tsukuyomi_does_not_split_http_denial(self):
        calls = []

        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            calls.append(str(req.url))
            return httpx.Response(403)

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(httpx.HTTPStatusError),
        ):
            tsukuyomi.fetch_tsukuyomi(client, tsukuyomi.TS_BROWSE)
        self.assertEqual(len(calls), 1)

    def test_seeded_sources_keep_verified_progress(self):
        for collector, url, first, provider in (
            (
                simkl,
                "https://api.simkl.com/anime",
                {"ids": {"simkl": 1}, "title": "One"},
                "simkl",
            ),
            (
                tmdb,
                "https://api.themoviedb.org/3/movie",
                {"id": 1, "title": "One"},
                "tmdb_movie",
            ),
        ):
            calls = []

            def handler(req):
                calls.append(req.url.path)
                if req.url.path.endswith("/1"):
                    return httpx.Response(200, json=first)
                return httpx.Response(429, headers={"Retry-After": "0"})

            with (
                patch(collector.__name__ + ".known_ids", return_value={"1", "2", "3"}),
                httpx.Client(transport=httpx.MockTransport(handler)) as client,
                self.assertRaises(PartialCatalogue) as partial,
            ):
                collector.fetch_titles(client, url)
            self.assertEqual([r["id"] for r in partial.exception.rows], ["1"], provider)
            self.assertEqual(len(calls), 3)

    def test_hikka_listing_survives_detail_failure(self):
        calls = []

        def handler(req):
            calls.append(req.method)
            if req.method == "POST":
                return httpx.Response(
                    200,
                    json={
                        "list": [
                            {"slug": "title-one", "title_en": "One", "mal_id": 123}
                        ],
                        "pagination": {"page": 1, "pages": 1, "total": 1},
                    },
                )
            return httpx.Response(429, headers={"Retry-After": "0"})

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            hikka.fetch_titles(client, "https://api.hikka.io/anime")
        self.assertEqual(partial.exception.rows[0]["id"], "title-one")
        self.assertEqual(partial.exception.rows[0]["mal"], "123")
        self.assertEqual(calls, ["POST", "GET", "GET"])

    def test_onwave_listing_survives_detail_failure(self):
        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if req.url.path == "/api/v1/catalog":
                return httpx.Response(
                    200,
                    json={
                        "pagination": {"page": 1, "perPage": 1, "total": 1},
                        "items": [{"id": 1, "title": "One"}],
                    },
                )
            return httpx.Response(429, headers={"Retry-After": "0"})

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            onwave.fetch_onwave(client, onwave.ONWAVE + "/api/v1/catalog")
        self.assertEqual(partial.exception.rows[0]["id"], "1")
        self.assertEqual(partial.exception.failure["reason"], "rate_limited")

    def test_tsukuyomi_split_respects_specific_robots_rule(self):
        calls = []

        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(
                    200,
                    text="User-agent: *\nDisallow: /api/\nDisallow: /api/library/media/browse?*perPage=25\n",
                )
            calls.append(str(req.url))
            return httpx.Response(200, content=b"x" * 10_000_001)

        with (
            patch.dict(
                os.environ,
                {
                    "MAPPINGS_ENABLE_TSUKUYOMI_TITLES": "1",
                    "MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED": "1",
                },
                clear=True,
            ),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaisesRegex(ValueError, "robots.txt"),
        ):
            tsukuyomi.fetch_tsukuyomi(client, tsukuyomi.TS_BROWSE)
        self.assertEqual(len(calls), 1)

    def test_voiranime_detail_denial_keeps_observed_cards_and_reports_partial(self):
        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if req.url.path == "/liste-danimes/":
                return httpx.Response(200, text=directory(1, last=1))
            return httpx.Response(403)

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            voiranime.fetch_titles(client, voiranime.DIRECTORY)
        self.assertEqual(partial.exception.failure["reason"], "access_denied")
        self.assertEqual([r["id"] for r in partial.exception.rows], ["title-1"])
        self.assertFalse(
            any(voiranime._CHECKPOINT in r for r in partial.exception.rows)
        )

    def test_voiranime_checkpoint_survives_snapshot_serialization(self):
        from anime_mapping_db.collectors.title_catalogues import download_catalogue
        from anime_mapping_db.reporting.catalogue_report import catalogue_stats

        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if req.url.path.startswith("/anime/"):
                return httpx.Response(200, text="<h1>Title</h1>")
            return httpx.Response(
                200, text=directory(voiranime.page_number(str(req.url)))
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ, {"MAPPINGS_VOIRANIME_TITLES_PERMISSION_CONFIRMED": "1"}
            ),
            patch("anime_mapping_db.collectors.voiranime._PAGE_BUDGET", 1),
            patch(
                "anime_mapping_db.collectors.title_catalogues.httpx.Client",
                return_value=client,
            ),
        ):
            target = Path(tmp) / "source.json"
            with self.assertRaises(PartialCatalogue):
                download_catalogue(
                    "titles_voiranime", voiranime.DIRECTORY, target, timeout=10
                )
            rows = json.loads(target.read_text())
            self.assertEqual(rows[0][voiranime._CHECKPOINT]["page"], 1)
            stats = catalogue_stats("titles_voiranime", target)
            self.assertEqual(stats["native_ids"], 1)
            self.assertEqual(stats["discovery_page"], 1)
            self.assertEqual(stats["coverage_basis"], "observed_paginated_catalogue")
