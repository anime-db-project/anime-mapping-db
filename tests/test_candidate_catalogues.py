from __future__ import annotations

import gzip
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.candidate_catalogues import (
    fetch_an1me,
    fetch_franime,
    fetch_sitemap,
    fetch_proxer,
)
from anime_mapping_db.collectors.telegram_catalogues import (
    flat_file_record,
    merge_flat,
    topic_record,
)
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    download_catalogue,
    import_catalogue,
    write_catalogue,
)
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import create_url_tables, write_title_urls


class CandidateCatalogueTests(unittest.TestCase):
    def client(self, routes):
        def response(request):
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow:\n")
            return routes(request)

        return httpx.Client(transport=httpx.MockTransport(response))

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_an1me_alias_and_numeric_url(self, _pace):
        def routes(request):
            self.assertEqual(request.url.params["per_page"], "100")
            return httpx.Response(
                200,
                headers={"X-WP-Total": "1", "X-WP-TotalPages": "1"},
                json=[
                    {
                        "id": 123,
                        "slug": "example-title",
                        "title": {"rendered": "Example &amp; title"},
                        "link": "https://an1me.to/anime/example-title/",
                    }
                ],
            )

        with self.client(routes) as client:
            rows = fetch_an1me(client, "https://an1me.to/wp-json/wp/v2/anime")
        self.assertEqual(rows[0]["title_names"][0]["name"], "Example & title")
        with (
            tempfile.TemporaryDirectory() as tmp,
            closing(sqlite3.connect(":memory:")) as conn,
        ):
            path = Path(tmp) / "source.json"
            path.write_text(json.dumps(rows))
            create_identifier_tables(conn)
            create_catalogue_tables(conn)
            create_title_names(conn)
            create_url_tables(conn)
            write_catalogue(conn, "titles_an1me", "fixture", path)
            write_title_names(conn, "titles_an1me", "fixture", path)
            write_title_urls(conn, "titles_an1me", "fixture", path)
            self.assertEqual(
                conn.execute(
                    "SELECT namespace,external_id,canonical_id FROM identifier_aliases"
                ).fetchall(),
                [("an1me_slug", "example-title", "123")],
            )
            self.assertEqual(
                conn.execute(
                    "SELECT provider,external_id FROM title_urls ORDER BY 1"
                ).fetchall(),
                [("an1me", "123"), ("an1me_slug", "example-title")],
            )
            self.assertEqual(list(import_catalogue("titles_an1me", path, conn)), [])

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_animezone_gzip_dedup(self, _pace):
        def routes(request):
            path = request.url.path
            if path == "/sitemap.xml":
                return httpx.Response(
                    200,
                    text="<sitemapindex><sitemap><loc>https://animezone.pl/sitemap-series-001.xml.gz</loc></sitemap><sitemap><loc>https://animezone.pl/sitemap-episodes-001.xml.gz</loc></sitemap></sitemapindex>",
                )
            if path == "/sitemap-series-001.xml.gz":
                return httpx.Response(
                    200,
                    content=gzip.compress(
                        b"<urlset><url><loc>https://animezone.pl/pl/series/example</loc></url><url><loc>https://animezone.pl/en/series/example</loc></url></urlset>"
                    ),
                )
            self.assertEqual(path, "/pl/series/example")
            key = "graphql:public:resolve:" + json.dumps(
                {"variables": {"slug": "example"}}
            )
            item = {
                "slug": "example",
                "kind": "WATCHABLE",
                "__typename": "SerieWatchable",
                "category": {"slug": "tv"},
                "title": "Example",
            }
            return httpx.Response(
                200,
                text='<script id="ng-state">'
                + json.dumps({key: {"data": {"singleSerie": item}}})
                + "</script>",
            )

        with self.client(routes) as client:
            rows = fetch_sitemap(
                client,
                "titles_animezone",
                "animezone",
                "https://animezone.pl/sitemap.xml",
                None,
            )
        self.assertEqual([r["id"] for r in rows], ["example"])

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_franime_scope_and_unverified_id(self, _pace):
        body = "\n".join(
            f"https://franime.fr/anime/example?s={s}&ep=&lang={lang}&anime_id={i}"
            for s, lang, i in [
                (1, "vo", 99),
                (1, "vf", 99),
                (2, "vo", 100),
                (2, "vf", 101),
            ]
        )
        with self.client(lambda r: httpx.Response(200, text=body)) as client:
            rows = fetch_franime(client, "https://franime.fr/sitemap_animes.txt")
        self.assertEqual([r["id"] for r in rows], ["example?s=1", "example?s=2"])
        self.assertEqual(
            rows[1]["external_references"]["franime_observed_id"], ["100", "101"]
        )
        self.assertNotIn("kitsu", rows[1])

    @patch.dict("os.environ", {"MAPPINGS_PROXER_API_KEY": "fixture"}, clear=True)
    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    @patch("anime_mapping_db.collectors.proxer.SUSPENDED_IMPORTERS", frozenset())
    @patch("anime_mapping_db.collectors._public_http.load_policy")
    def test_proxer_deduplicates_anime(self, policy, _pace):
        from dataclasses import replace
        from anime_mapping_db.collectors.crawler_policy import load_policy

        policy.return_value = replace(load_policy("titles_proxer"), enabled=True)
        with self.client(
            lambda r: httpx.Response(
                200,
                json={
                    "error": 0,
                    "data": [
                        {"id": "123", "kat": "anime", "name": "Example"},
                        {"id": "123", "kat": "anime", "name": "Example"},
                        {"id": "124", "kat": "manga", "name": "Manga"},
                    ],
                },
            )
        ) as client:
            rows = fetch_proxer(client, "https://proxer.me/api/v1/list/entrysearch")
        self.assertEqual([r["id"] for r in rows], ["123"])

    @patch.dict("os.environ", {}, clear=True)
    @patch("anime_mapping_db.collectors.title_catalogues.httpx.Client")
    def test_permission_before_network(self, client):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                download_catalogue(
                    "titles_an1me",
                    "https://an1me.to/wp-json/wp/v2/anime",
                    Path(tmp) / "out.json",
                    timeout=10,
                )
        client.assert_not_called()

    def test_correct_telegram_scopes(self):
        one = flat_file_record(100, 10, "[DUB] Example - 01 [1080p].mkv")
        two = flat_file_record(100, 11, "[DUB] Example - 02 [1080p].mkv")
        self.assertEqual(one["id"], two["id"])
        rows = merge_flat([one], [two])
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]["external_references"]["dublyazhnaya_telegram_message"],
            ["100:10", "100:11"],
        )
        self.assertIsNone(flat_file_record(100, 12, "unrelated.mkv"))
        self.assertIsNone(topic_record(200, 1, "General"))
        self.assertEqual(topic_record(200, 50, "Example")["id"], "200:50")
