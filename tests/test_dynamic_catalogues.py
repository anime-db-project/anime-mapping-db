from __future__ import annotations

import html
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.dynamic_catalogues import (
    AZ_INDEX,
    CatalogueReader,
    TS_BROWSE,
    applicable_disallows,
    collect_pages,
    fetch_anizone,
    fetch_tsukuyomi,
    ts_row,
)
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    download_catalogue,
    import_catalogue,
    write_catalogue,
)
from anime_mapping_db.identifier_types import (
    IdentifierResolver,
    create_identifier_tables,
)
from anime_mapping_db.source_identity import create_source_views
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import create_url_tables, write_title_urls


ROBOTS = """User-agent: *
Content-Signal: search=yes,ai-train=no
Allow: /

User-agent: GPTBot
Disallow: /

User-agent: *
Disallow: /admin
"""
UA = "anime-mapping-db/0.4 (+https://github.com/anime-db-project/anime-mapping-db)"


def az_item(native, title):
    return {
        "slug": native,
        "url": "http://anizone.to/anime/" + native,
        "main_title": title,
        "title_list": {"5": title, "8": "日本語"},
        "cover": "https://example.invalid/not-collected",
    }


def ts_item(slug, mal, numeric):
    return {
        "slug": slug,
        "type": "ANIME",
        "id": numeric,
        "idMal": mal,
        "title": {"romaji": "Example", "english": "Test", "native": "日本語"},
        "synonyms": ["Alias"],
        "episodeData": [{"ignored": True}],
    }


def az_html(items, cursor, more):
    data = json.dumps(items, ensure_ascii=True)
    literal = json.dumps(data)[1:-1].replace(r"\"", r"\u0022").replace("'", r"\u0027")
    expression = (
        "{ items: JSON.parse('"
        + literal
        + "'), nextCursor: "
        + (repr(cursor) if cursor is not None else "null")
        + ", hasMore: "
        + str(more).lower()
        + ", loadMore() { $wire.loadPage(this.nextCursor); } }"
    )
    snap = html.escape(json.dumps({"memo": {"name": "pages.anime-index"}}), quote=True)
    return (
        '<div wire:snapshot="' + snap + '">'
        '<div x-data="' + html.escape(expression, quote=True) + '"></div></div>'
        '<script data-csrf="fixture-only" data-update-uri="/livewire/update"></script>'
    )


class DynamicCatalogueTests(unittest.TestCase):
    def client(self, route):
        return httpx.Client(
            transport=httpx.MockTransport(route), headers={"User-Agent": UA}
        )

    def test_merge_wildcard_groups_and_agent_specific_rules(self):
        rules = applicable_disallows(
            ROBOTS + "Disallow: /api/\nDisallow: /*private$\n", UA
        )
        self.assertTrue(any(r.search("/api/library/media/browse") for r in rules))
        self.assertTrue(any(r.search("/folder/private") for r in rules))
        self.assertFalse(any(r.search("/anime") for r in rules))
        self.assertTrue(
            any(r.search("/anime") for r in applicable_disallows(ROBOTS, "GPTBot"))
        )

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_anizone_cursor_and_embedded_json(self, _pace):
        seen = []

        def route(r):
            seen.append((r.method, r.url.path))
            if r.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            if r.url.path == "/anime":
                return httpx.Response(
                    200,
                    text=az_html(
                        [az_item("abcd1234", "A 'quoted' title")], "cursor-one", True
                    ),
                )
            self.assertEqual(r.url.path, "/livewire/update")
            data = json.loads(r.content)
            self.assertEqual(
                data["components"][0]["calls"][0]["params"], ["cursor-one"]
            )
            self.assertEqual(data["_token"], "fixture-only")
            return httpx.Response(
                200,
                json={
                    "components": [
                        {
                            "snapshot": json.dumps(
                                {"memo": {"name": "pages.anime-index"}}
                            ),
                            "effects": {
                                "dispatches": [
                                    {
                                        "name": "items-loaded",
                                        "params": {
                                            "items": [az_item("bcde1234", "Second")],
                                            "nextCursor": None,
                                            "hasMore": False,
                                        },
                                    }
                                ]
                            },
                        }
                    ]
                },
            )

        # The fixture mimics Laravel's escaping of single quotes, not arbitrary
        # javascript evaluation.
        with self.client(route) as c:
            rows = fetch_anizone(c, AZ_INDEX)
        self.assertEqual([r["id"] for r in rows], ["abcd1234", "bcde1234"])
        self.assertEqual(rows[0]["title_names"][0]["name"], "A 'quoted' title")
        self.assertEqual(
            rows[0]["title_urls"][0]["url"], "https://anizone.to/anime/abcd1234"
        )
        self.assertNotIn("cover", rows[0])
        self.assertEqual(
            seen,
            [("GET", "/robots.txt"), ("GET", "/anime"), ("POST", "/livewire/update")],
        )

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_anizone_robots_denies_post(self, _pace):
        def route(r):
            if r.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS + "Disallow: /livewire/\n")
            self.assertEqual(r.url.path, "/anime")
            return httpx.Response(
                200, text=az_html([az_item("abcd1234", "Title")], "cursor-one", True)
            )

        with self.client(route) as c, self.assertRaisesRegex(ValueError, "robots.txt"):
            fetch_anizone(c, AZ_INDEX)

    @patch.dict("os.environ", {}, clear=True)
    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_tsukuyomi_robots_denies_api_even_with_allow(self, _pace):
        def route(r):
            self.assertEqual(r.url.path, "/robots.txt")
            return httpx.Response(200, text=ROBOTS + "Disallow: /api/\n")

        with self.client(route) as c, self.assertRaisesRegex(ValueError, "robots.txt"):
            fetch_tsukuyomi(c, TS_BROWSE)

    @patch.dict(
        "os.environ",
        {
            "MAPPINGS_ENABLE_TSUKUYOMI_TITLES": "1",
            "MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED": "1",
        },
        clear=True,
    )
    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_tsukuyomi_authorized_browse_only(self, _pace):
        calls = []

        def route(r):
            calls.append(r.url.path)
            if r.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS + "Disallow: /api/\n")
            self.assertEqual(r.url.path, "/api/library/media/browse")
            return httpx.Response(
                200,
                json={
                    "data": {
                        "Page": {
                            "pageInfo": {
                                "total": 1,
                                "currentPage": 1,
                                "lastPage": 1,
                                "hasNextPage": False,
                                "perPage": 50,
                            },
                            "media": [ts_item("example-AbC123", 123, 123)],
                        }
                    }
                },
            )

        with self.client(route) as c:
            self.assertEqual(fetch_tsukuyomi(c, TS_BROWSE)[0]["id"], "AbC123")
            reader = CatalogueReader(c, "titles_tsukuyomi", "https://tsukuyomi.tv")
            for url in [
                "https://tsukuyomi.tv/api/other",
                "https://tsukuyomi.tv/api/library/media/browse?unapproved=1",
                "https://example.invalid/api/library/media/browse",
            ]:
                with self.assertRaises(ValueError):
                    reader.get(url)
        self.assertEqual(
            calls, ["/robots.txt", "/api/library/media/browse", "/robots.txt"]
        )

    @patch.dict(
        "os.environ",
        {
            "MAPPINGS_ENABLE_TSUKUYOMI_TITLES": "1",
            "MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED": "1",
        },
        clear=True,
    )
    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_tsukuyomi_explicit_denial_remains(self, _pace):
        for robots in (
            ROBOTS + "Disallow: /api/\nDisallow: /api/library/media/browse\n",
            ROBOTS + "Disallow: /api/\nUser-agent: anime-mapping-db\nDisallow: /api/\n",
        ):

            def route(r):
                self.assertEqual(r.url.path, "/robots.txt")
                return httpx.Response(200, text=robots)

            with (
                self.client(route) as c,
                self.assertRaisesRegex(ValueError, "robots.txt"),
            ):
                fetch_tsukuyomi(c, TS_BROWSE)

    @patch.dict(
        "os.environ",
        {
            "MAPPINGS_ENABLE_TSUKUYOMI_TITLES": "1",
            "MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED": "1",
        },
        clear=True,
    )
    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_tsukuyomi_http_denial_remains(self, _pace):
        calls = []

        def route(r):
            calls.append(r.url.path)
            if r.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS + "Disallow: /api/\n")
            return httpx.Response(403, text="Forbidden")

        with self.client(route) as c, self.assertRaises(httpx.HTTPStatusError):
            fetch_tsukuyomi(c, TS_BROWSE)
        self.assertEqual(calls, ["/robots.txt", "/api/library/media/browse"])

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_tsukuyomi_short_page_and_explicit_mal(self, _pace):
        def route(r):
            if r.url.path == "/robots.txt":
                return httpx.Response(200, text=ROBOTS)
            p = int(r.url.params["page"])
            items = (
                [ts_item("example-AbC123", 123, 123)]
                if p == 1
                else [ts_item("other-ZYX987", 456, 654)]
            )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "Page": {
                            "pageInfo": {
                                "total": 51,
                                "currentPage": p,
                                "lastPage": 2,
                                "hasNextPage": p == 1,
                                "perPage": 50,
                            },
                            "media": items,
                        }
                    }
                },
            )

        with self.client(route) as c:
            rows = fetch_tsukuyomi(c, TS_BROWSE)
        self.assertEqual([r["id"] for r in rows], ["AbC123", "ZYX987"])
        self.assertEqual(rows[1]["mal"], "456")
        self.assertEqual(
            rows[1]["external_references"], {"tsukuyomi_observed_id": ["654"]}
        )
        self.assertNotIn("anilist", rows[1])
        self.assertNotIn("external_references", rows[0])
        self.assertNotIn("episodeData", rows[0])

    def test_conflicting_native_identity_is_rejected(self):
        row = ts_row(ts_item("example-AbC123", 123, 123))
        other = ts_row(ts_item("changed-AbC123", 456, 456))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            collect_pages([[row], [other]])

    def test_tsukuyomi_database_and_reference_scope(self):
        row = ts_row(ts_item("example-AbC123", 123, 456))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "source.json"
            db = root / "runtime.db"
            path.write_text(json.dumps([row]))
            with closing(sqlite3.connect(db)) as conn:
                create_identifier_tables(conn)
                create_catalogue_tables(conn)
                create_title_names(conn)
                create_url_tables(conn)
                write_catalogue(conn, "titles_tsukuyomi", "fixture", path)
                write_title_names(conn, "titles_tsukuyomi", "fixture", path)
                write_title_urls(conn, "titles_tsukuyomi", "fixture", path)
                self.assertEqual(
                    conn.execute(
                        "SELECT target_provider,target_id,relation_scope FROM title_catalogue_references ORDER BY 1"
                    ).fetchall(),
                    [
                        ("mal", "123", "title_reference"),
                        ("tsukuyomi_observed_id", "456", "unverified_title_scope"),
                    ],
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT provider,external_id,url FROM title_urls"
                    ).fetchall(),
                    [
                        (
                            "tsukuyomi",
                            "AbC123",
                            "https://tsukuyomi.tv/anime/example-AbC123",
                        )
                    ],
                )
                self.assertEqual(
                    list(import_catalogue("titles_tsukuyomi", path, conn)), []
                )
                create_source_views(conn)
                conn.commit()
            resolver = IdentifierResolver(db)
            self.assertEqual(
                resolver.canonical("tsukuyomi", "example-AbC123", id_type="slug"),
                ("tsukuyomi", "AbC123"),
            )
            self.assertEqual(
                resolver.canonical("tsukuyomi", "AbC123", id_type="id"),
                ("tsukuyomi", "AbC123"),
            )

    @patch.dict("os.environ", {}, clear=True)
    @patch("anime_mapping_db.collectors.title_catalogues.httpx.Client")
    def test_permission_before_network(self, client):
        with tempfile.TemporaryDirectory() as tmp:
            for importer, url in [
                ("titles_anizone", AZ_INDEX),
                ("titles_tsukuyomi", TS_BROWSE),
            ]:
                with self.assertRaises(ValueError):
                    download_catalogue(
                        importer, url, Path(tmp) / "source.json", timeout=10
                    )
        client.assert_not_called()
