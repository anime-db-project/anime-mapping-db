from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.three_catalogues import (
    BSTO,
    PublicReader,
    ONWAVE,
    VOST,
    bsto_row,
    fetch_bsto,
    fetch_onwave,
    fetch_vost,
    vost_row,
)
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    download_catalogue,
    import_catalogue,
    write_catalogue,
)
from anime_mapping_db.config.sources import SOURCE_SPECS
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.storage.registry import finalize_registry
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import (
    create_url_tables,
    parse_card_id,
    write_title_urls,
)


class ThreeCataloguesTests(unittest.TestCase):
    def test_onwave_full_list_and_incremental_details(self):
        requests = []

        def handler(req):
            requests.append(str(req.url))
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow: /admin\n")
            if req.url.path == "/api/v1/catalog":
                page = int(req.url.params["page"])
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": page,
                                "title": f"Название {page}",
                                "poster": "ignored",
                            }
                        ],
                        "pagination": {"page": page, "perPage": 1, "total": 2},
                    },
                )
            if req.url.path.startswith("/api/v1/anime/"):
                native = int(req.url.path.rsplit("/", 1)[1])
                return httpx.Response(
                    200,
                    json={
                        "id": native,
                        "title": f"Название {native}",
                        "originalTitle": "Original",
                        "alternateTitle": "Алиас",
                        "shikimoriId": str(native + 100),
                        "description": "ignored",
                        "episodes": [{"player": "ignored"}],
                    },
                )
            raise AssertionError(req.url)

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            patch("anime_mapping_db.collectors.onwave.ONWAVE_DETAIL_LIMIT", 1),
        ):
            rows = fetch_onwave(client, ONWAVE + "/api/v1/catalog")
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["shikimori"], "101")
            self.assertNotIn("shikimori", rows[1])
            self.assertNotIn("description", rows[0])
            self.assertNotIn("episodes", rows[0])
            self.assertEqual(rows[0]["title_names"][0]["language"], "ru")
            rows = fetch_onwave(client, ONWAVE + "/api/v1/catalog", rows)
            self.assertEqual([r["shikimori"] for r in rows], ["101", "102"])
            self.assertEqual(sum("/api/v1/anime/" in r for r in requests), 2)
            self.assertTrue(
                all("player=" not in r and "episode=" not in r for r in requests)
            )
        with (
            tempfile.TemporaryDirectory() as d,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(d) / "data.json"
            p.write_text(json.dumps(rows))
            create_catalogue_tables(c)
            create_title_names(c)
            create_identifier_tables(c)
            create_url_tables(c)
            write_catalogue(c, "titles_onwave", "fixture", p)
            write_title_names(c, "titles_onwave", "fixture", p)
            write_title_urls(c, "titles_onwave", "fixture", p)
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_catalogue_ids").fetchone(), (2,)
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM title_catalogue_references WHERE target_provider='shikimori'"
                ).fetchone(),
                (2,),
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_names").fetchone(), (6,)
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_urls").fetchone(), (2,)
            )
            self.assertEqual(list(import_catalogue("titles_onwave", p, c)), [])

    def test_vost_sitemap_stops_at_denial(self):
        url = VOST + "/tip/tv/123-example.html"
        calls = []

        def handler(req):
            calls.append(req.url.path)
            if req.url.path == "/robots.txt":
                return httpx.Response(
                    200, text="User-agent: *\nDisallow: /*?*\nDisallow: /play/\n"
                )
            if req.url.path == "/sitemap.xml":
                return httpx.Response(
                    200,
                    text=f"<urlset><url><loc>{url}</loc></url><url><loc>{VOST}/play/123</loc></url></urlset>",
                )
            return httpx.Response(403)

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as c,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            with patch.dict(
                os.environ, {"MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED": ""}
            ):
                rows = fetch_vost(c, VOST + "/sitemap.xml")
            self.assertEqual(calls, ["/robots.txt", "/sitemap.xml"])
            self.assertEqual([(r["id"], r["title_names"]) for r in rows], [("123", [])])
            calls.clear()
            from anime_mapping_db.pipeline.collection_failures import PartialCatalogue

            with (
                patch.dict(
                    os.environ, {"MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED": "1"}
                ),
                self.assertRaises(PartialCatalogue) as failure,
            ):
                fetch_vost(c, VOST + "/sitemap.xml")
            rows = failure.exception.rows
            self.assertEqual(failure.exception.failure["reason"], "access_denied")
        self.assertEqual(
            calls, ["/robots.txt", "/sitemap.xml", "/tip/tv/123-example.html"]
        )
        self.assertEqual([(r["id"], r["title_names"]) for r in rows], [("123", [])])
        row = vost_row(
            url, "<title>Русское название / Original Title [TV] — AnimeVost</title>"
        )
        self.assertEqual(row["id"], "123")
        self.assertEqual(row["slug"], "example")
        self.assertEqual([n["language"] for n in row["title_names"]], ["ru", "und"])
        self.assertEqual(parse_card_id(url), ("animevost", "123"))
        with (
            tempfile.TemporaryDirectory() as d,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(d) / "data.json"
            p.write_text(json.dumps([row]))
            create_catalogue_tables(c)
            create_identifier_tables(c)
            write_catalogue(c, "titles_animevost", "fixture", p)
            self.assertEqual(
                c.execute(
                    "SELECT namespace,external_id,canonical_id FROM identifier_aliases"
                ).fetchall(),
                [("animevost_slug", "example", "123")],
            )

    def test_bsto_series_season_scope_and_filter(self):
        url = BSTO + "/serie/Example"
        html = '<h2>Example | Alternativ</h2><div class="infos"><span>Genres</span><span>Anime, Action</span></div><a href="/serie/Example/1">One</a><a href="/serie/Example/2">Two</a><a href="/serie/Example/0">Specials</a><a href="/serie/Example/2/1">Episode</a><a href="/serie/Other/2">Other</a>'
        row = bsto_row(url, html)
        self.assertEqual(row["id"], "Example")
        self.assertEqual(
            row["external_references"], {"bsto_season": ["Example?s=1", "Example?s=2"]}
        )
        self.assertIsNone(bsto_row(url, html.replace("Anime, Action", "Drama")))
        self.assertIsNone(parse_card_id(url + "/2/1"))
        self.assertEqual(parse_card_id(url + "/2"), ("bsto_season", "Example?s=2"))
        self.assertEqual(parse_card_id(url), ("bsto_series", "Example"))
        with (
            tempfile.TemporaryDirectory() as d,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(d) / "data.json"
            p.write_text(json.dumps([row]))
            create_catalogue_tables(c)
            create_title_names(c)
            create_identifier_tables(c)
            create_url_tables(c)
            write_catalogue(c, "titles_bsto", "fixture", p)
            write_title_names(c, "titles_bsto", "fixture", p)
            write_title_urls(c, "titles_bsto", "fixture", p)
            self.assertEqual(
                c.execute(
                    "SELECT provider,external_id,target_provider,target_id,relation_scope FROM title_catalogue_references ORDER BY target_id"
                ).fetchall(),
                [
                    (
                        "bsto_series",
                        "Example",
                        "bsto_season",
                        "Example?s=1",
                        "season_reference",
                    ),
                    (
                        "bsto_series",
                        "Example",
                        "bsto_season",
                        "Example?s=2",
                        "season_reference",
                    ),
                ],
            )
            self.assertEqual(
                c.execute(
                    "SELECT namespace,identifier_type FROM identifier_namespaces WHERE namespace LIKE 'bsto_%' ORDER BY namespace"
                ).fetchall(),
                [("bsto_season", "season"), ("bsto_series", "series")],
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_urls").fetchone(), (3,)
            )
            self.assertEqual(list(import_catalogue("titles_bsto", p, c)), [])

    def test_robots_path_query_and_wildcard(self):
        calls = []

        def handler(req):
            calls.append(req.url.path)
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /?\nDisallow: /*?*\nDisallow: /%62locked\nDisallow: /private$\n",
            )

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            patch.dict(
                os.environ, {"MAPPINGS_ANIMEVOST_ROBOTS_PERMISSION_CONFIRMED": "0"}
            ),
        ):
            reader = PublicReader(client, "titles_animevost", VOST)
            reader.get(VOST + "/sitemap.xml")
            reader.get(VOST + "/private-public")
            for path in ("/?x=1", "/sitemap.xml?x=1", "/blocked", "/private"):
                with self.assertRaisesRegex(ValueError, "robots.txt"):
                    reader.get(VOST + path)
        self.assertEqual(calls, ["/robots.txt", "/sitemap.xml", "/private-public"])

    def test_permissions_before_network(self):
        for importer, brand in (
            ("titles_onwave", "ONWAVE"),
            ("titles_animevost", "ANIMEVOST"),
            ("titles_bsto", "BSTO"),
        ):
            spec = next(s for s in SOURCE_SPECS if s.importer == importer)
            expected = f"MAPPINGS_{brand}_TITLES_PERMISSION_CONFIRMED"
            self.assertEqual(spec.permission_env, expected)
            with (
                patch.dict(os.environ, {expected: ""}),
                patch(
                    "anime_mapping_db.collectors.title_catalogues.httpx.Client",
                    side_effect=AssertionError("network used"),
                ),
            ):
                with self.assertRaises(ValueError):
                    download_catalogue(importer, spec.url, Path("unused"), timeout=1)
