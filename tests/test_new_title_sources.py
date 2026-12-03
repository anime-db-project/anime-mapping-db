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

from anime_mapping_db.collectors.animego import (
    DIRECTORY,
    Page,
    card,
    project_card,
    fetch_animego,
)
from anime_mapping_db.collectors.title_catalogues import (
    project_soruly_chinese,
    download_catalogue,
    write_catalogue,
    import_catalogue,
    create_catalogue_tables,
)
from anime_mapping_db.config.title_catalogue_specs import CATALOGUES
from anime_mapping_db.config.sources import SOURCE_SPECS
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import (
    create_url_tables,
    write_title_urls,
    parse_card_id,
)


class NewSourcesTests(unittest.TestCase):
    def test_soruly_independent_dataset(self):
        rows = project_soruly_chinese(
            [
                {
                    "id": 1,
                    "title": "星際牛仔",
                    "synonyms": ["Cowboy Bebop", "カウボーイビバップ"],
                }
            ]
        )
        self.assertEqual(
            [x["language"] for x in rows[0]["title_names"]], ["zh", "und", "und"]
        )
        spec = next(s for s in SOURCE_SPECS if s.importer == "titles_soruly_chinese")
        self.assertEqual(
            spec.permission_env, "MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED"
        )
        with patch.dict(
            os.environ,
            {
                "MAPPINGS_ANILIST_TITLES_PERMISSION_CONFIRMED": "1",
                "MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED": "",
            },
        ):
            with self.assertRaises(ValueError):
                download_catalogue(spec.importer, spec.url, Path("unused"), timeout=1)
        with self.assertRaises(ValueError):
            project_soruly_chinese(
                [
                    {"id": 1, "title": "a", "synonyms": []},
                    {"id": 1, "title": "b", "synonyms": []},
                ]
            )
        with (
            tempfile.TemporaryDirectory() as tmp,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(tmp) / "s.json"
            p.write_text(json.dumps(rows))
            create_title_names(c)
            create_catalogue_tables(c)
            write_title_names(c, spec.importer, spec.name, p)
            write_catalogue(c, spec.importer, spec.name, p)
            self.assertEqual(
                c.execute("SELECT * FROM title_catalogue_ids").fetchall(),
                [("anilist", "1", spec.name)],
            )
            self.assertEqual(list(import_catalogue(spec.importer, p, c)), [])

    def test_animego_public_title_metadata_and_alias(self):
        url = DIRECTORY + "/test-title-123"
        html = """<div class="entity"><h1 class="entity__title">Название</h1>
            <div class="entity__title-synonyms">Test title</div>
            <a itemprop="sameAs" href="https://myanimelist.net/anime/1">MAL</a>
            <a href="https://myanimelist.net/anime/999">Unrelated</a></div>
            <a itemprop="sameAs" href="https://anilist.co/anime/999">Unrelated outside</a>"""
        row = project_card(url, html)
        self.assertEqual(
            (row["id"], row["slug"], row["mal"]), ("123", "test-title", "1")
        )
        self.assertNotIn("anilist", row)
        self.assertEqual(parse_card_id(url), ("animego", "123"))
        self.assertIsNone(card("https://animego.me.evil.invalid/anime/test-123"))
        self.assertIsNone(card(url + "?foo=bar"))
        with (
            tempfile.TemporaryDirectory() as tmp,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(tmp) / "s.json"
            p.write_text(json.dumps([row]))
            create_title_names(c)
            create_catalogue_tables(c)
            create_identifier_tables(c)
            create_url_tables(c)
            write_catalogue(c, "titles_animego", "fixture", p)
            write_title_names(c, "titles_animego", "fixture", p)
            write_title_urls(c, "titles_animego", "fixture", p)
            self.assertEqual(
                c.execute(
                    "SELECT namespace,external_id,canonical_id FROM identifier_aliases"
                ).fetchall(),
                [("animego_slug", "test-title", "123")],
            )
            self.assertEqual(
                c.execute(
                    "SELECT target_provider,target_id FROM title_catalogue_references"
                ).fetchall(),
                [("mal", "1")],
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_names").fetchone(), (2,)
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_url_parts").fetchone(), (2,)
            )

    def test_animego_respects_robots_and_pagination(self):
        requests = []

        def handler(req):
            requests.append(req.url.path)
            pages = {"/robots.txt": "User-agent: *\nDisallow: /anime\n"}
            return httpx.Response(200, text=pages.get(req.url.path, "<html></html>"))

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as c,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            with self.assertRaisesRegex(ValueError, "disallows"):
                fetch_animego(c, DIRECTORY)
        self.assertEqual(requests, ["/robots.txt"])
        page = Page()
        page.feed(
            '<div class="ani-grid__item-title"><a href="/anime/test-123">Title</a></div><a href="/anime/2">Next</a><a href="/anime/other-456">Other</a>'
        )
        self.assertEqual(set(page.cards), {"123"})
        self.assertEqual(page.pages, {2})

    def test_animego_two_page_complete_metadata_catalogue(self):
        requests = []

        def handler(req):
            path = req.url.path
            requests.append(path)
            if path == "/robots.txt":
                html = "User-agent: *\nDisallow: /embed/\n"
            elif path == "/anime":
                html = '<div class="ani-grid__item-title"><a href="/anime/one-1">One</a></div><div class="ani-grid__item-title"><a href="/anime/two-2">Two</a></div><a href="/anime/2">Next</a>'
            elif path == "/anime/2":
                html = '<div class="ani-grid__item-title"><a href="/anime/three-3">Three</a></div>'
            else:
                html = '<div class="entity"><h1 class="entity__title">Title</h1><a itemprop="sameAs" href="https://myanimelist.net/anime/1">Reference</a></div>'
            return httpx.Response(200, text=html)

        with (
            httpx.Client(transport=httpx.MockTransport(handler)) as c,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
        ):
            rows = fetch_animego(c, DIRECTORY)
        self.assertEqual({row["id"] for row in rows}, {"1", "2", "3"})
        self.assertEqual(len(requests), 6)
        with (
            tempfile.TemporaryDirectory() as tmp,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            p = Path(tmp) / "animego.json"
            p.write_text(json.dumps(rows))
            self.assertEqual(list(import_catalogue("titles_animego", p, c)), [])
