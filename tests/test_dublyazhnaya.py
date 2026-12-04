from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.dublyazhnaya import (
    CATALOGUE,
    fetch_titles,
    project_catalogue,
)
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    download_catalogue,
    import_catalogue,
    write_catalogue,
)
from anime_mapping_db.config import SOURCE_SPECS, source_preflight
from anime_mapping_db.manual_urls import load_manual_urls
from anime_mapping_db.source_links import refresh_automatic_source_links
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import create_url_tables, write_title_urls


class StudioTests(unittest.TestCase):
    def fixture(self):
        return {
            "anime": [
                {"title": "Пример", "source": "https://www.kinopoisk.ru/series/123/"},
                {"title": "Другой", "source": "https://www.kinopoisk.ru/film/456/"},
                {"title": "Скрытый", "hidden": True},
            ],
            "drama": [
                {"title": "Дорама", "source": "https://www.kinopoisk.ru/series/789/"}
            ],
            "show": [
                {"title": "Шоу", "source": "https://www.kinopoisk.ru/series/111/"}
            ],
        }

    @patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace")
    def test_collection_and_robots(self, pace):
        for status, robots, accepted in (
            (404, "Not Found", True),
            (200, "User-agent: *\nDisallow:\n", True),
            (200, "User-agent: *\nDisallow: /projects.json\n", False),
            (403, "Forbidden", False),
        ):
            requests = []

            def response(request):
                requests.append(request.url.path)
                if request.url.path == "/robots.txt":
                    return httpx.Response(status, text=robots)
                self.assertEqual(str(request.url), CATALOGUE)
                return httpx.Response(200, json=self.fixture())

            with (
                self.subTest(status=status, robots=robots),
                httpx.Client(transport=httpx.MockTransport(response)) as client,
            ):
                if accepted:
                    rows = fetch_titles(client, CATALOGUE)
                    self.assertEqual([x["id"] for x in rows], ["123", "456"])
                    self.assertEqual(requests, ["/robots.txt", "/projects.json"])
                else:
                    with self.assertRaises(ValueError):
                        fetch_titles(client, CATALOGUE)
                    self.assertEqual(requests, ["/robots.txt"])

    def test_permission_and_attribution(self):
        spec = next(s for s in SOURCE_SPECS if s.importer == "titles_dublyazhnaya")
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(source_preflight(spec), "permission_not_confirmed")
            with patch(
                "anime_mapping_db.collectors.title_catalogues.httpx.Client"
            ) as client:
                with self.assertRaises(ValueError):
                    download_catalogue(
                        spec.importer, spec.url, Path("unused"), timeout=1
                    )
                client.assert_not_called()
        with patch.dict(
            "os.environ",
            {"MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED": "1"},
            clear=True,
        ):
            self.assertIsNone(source_preflight(spec))
        rows = project_catalogue(self.fixture())
        with (
            tempfile.TemporaryDirectory() as tmp,
            closing(sqlite3.connect(":memory:")) as c,
        ):
            path = Path(tmp) / "studio.json"
            path.write_text(json.dumps(rows))
            create_title_names(c)
            create_catalogue_tables(c)
            create_url_tables(c)
            load_manual_urls(c)
            write_catalogue(c, spec.importer, spec.name, path)
            write_title_names(c, spec.importer, spec.name, path)
            write_title_urls(c, spec.importer, spec.name, path)
            refresh_automatic_source_links(c)
            self.assertEqual(
                c.execute(
                    "SELECT provider,external_id,dataset FROM title_catalogue_ids ORDER BY external_id"
                ).fetchall(),
                [("kinopoisk", "123", spec.name), ("kinopoisk", "456", spec.name)],
            )
            self.assertEqual(
                c.execute(
                    "SELECT language,name FROM title_names ORDER BY external_id"
                ).fetchall(),
                [("ru", "Пример"), ("ru", "Другой")],
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_urls").fetchone()[0], 2
            )
            self.assertEqual(list(import_catalogue(spec.importer, path, c)), [])
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM source_links WHERE source='dublyazhnaya' AND url='https://boosty.to/dubl'"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM source_links WHERE source='dublyazhnaya' AND url=? AND basis='hybrid'",
                    (CATALOGUE,),
                ).fetchone()[0],
                1,
            )

    def test_unknown_reference_rejected(self):
        data = self.fixture()
        data["anime"][0]["source"] = "https://example.com/series/123/"
        with self.assertRaises(ValueError):
            project_catalogue(data)
