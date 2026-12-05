from __future__ import annotations

import gzip
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.catalogue_quality import animezone_admitted
from anime_mapping_db.collectors import animezone
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    write_catalogue,
)
from anime_mapping_db.pipeline.collection_failures import PartialCatalogue
from anime_mapping_db.reporting.catalogue_report import catalogue_stats
from anime_mapping_db.title_names import create_title_names, write_title_names
from anime_mapping_db.title_urls import create_url_tables, write_title_urls


DATASET = "ANIMEZONE title and alias catalogue"
IMPORTER = "titles_animezone"


def address(native):
    return animezone.ORIGIN + "/pl/series/" + native


def body(native, category="tv", kind="WATCHABLE", typename="SerieWatchable", **extra):
    item = {
        "slug": native,
        "kind": kind,
        "__typename": typename,
        "category": {"slug": category},
        "title": "Observed title",
        "nativeTitle": "作品",
        "nativeLanguage": {"code": "ja"},
        "synonyms": ["Observed alias"],
        "externalLinks": [
            {"url": "https://myanimelist.net/anime/58985/Example"},
            {"url": "https://anidb.net/perl-bin/animedb.pl?show=anime&aid=18736"},
            {"url": "https://myanimelist.net/manga/123/Example"},
        ],
        **extra,
    }
    key = "graphql:public:resolve:" + json.dumps(
        {"query": "query SingleSerie", "variables": {"slug": native}}
    )
    return (
        '<script id="ng-state">'
        + json.dumps({key: {"data": {"singleSerie": item}}})
        + "</script>"
    )


def projected(native, *args, **kwargs):
    return animezone.project_card(
        native, address(native), body(native, *args, **kwargs)
    )


def tables(conn):
    create_title_names(conn)
    create_catalogue_tables(conn)
    create_url_tables(conn)


def write_all(conn, path=None, previous_db=None):
    for writer in (write_catalogue, write_title_names, write_title_urls):
        writer(conn, IMPORTER, DATASET, path, previous_db)


class CatalogueQualityTests(unittest.TestCase):
    def test_watchable_formats_and_reference_scope(self):
        for fmt in ("tv", "movie", "ova"):
            row = projected("valid-" + fmt, fmt)
            self.assertTrue(animezone_admitted(row))
            self.assertEqual(
                row["external_references"], {"mal": ["58985"], "anidb": ["18736"]}
            )
            self.assertEqual(
                [x["language"] for x in row["title_names"] if x["kind"] == "original"],
                ["ja"],
            )

    def test_readable_and_unknown_format_never_admitted(self):
        for row in (
            projected("readable", "manga", "READABLE", "SerieReadable"),
            projected("unknown", "unknown"),
            projected("conflict", "tv", "READABLE", "SerieWatchable"),
            {
                "id": "legacy",
                "title_names": [
                    {"field": "title", "kind": "primary", "name": "Looks like anime"}
                ],
            },
        ):
            self.assertFalse(animezone_admitted(row))
            if "catalogue_scope" in row:
                self.assertEqual(row["title_names"], [])
                self.assertNotIn("external_references", row)

    def test_card_identity_must_match(self):
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            animezone.project_card("wrong", address("wrong"), body("different"))
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            animezone.project_card(
                "wrong", address("wrong"), body("wrong", slug="different")
            )

    def test_reference_parser_rejects_non_anime_and_ambiguous_routes(self):
        for url in (
            "https://myanimelist.net/manga/123/Example",
            "https://other.invalid/anime/123",
            "https://anidb.net/perl-bin/animedb.pl?show=manga&aid=123",
            "https://anidb.net/perl-bin/animedb.pl?show=anime&aid=123&aid=456",
            "https://myanimelist.net/anime/123?foo=bar",
        ):
            self.assertIsNone(animezone.explicit_reference(url))

    def test_all_runtime_projections_filter_mixed_inventory(self):
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as conn:
            path = Path(tmp) / "source.json"
            rows = [
                projected("valid"),
                projected("manga", "manga", "READABLE", "SerieReadable"),
                animezone.row_for("animezone", "unknown", address("unknown")),
            ]
            # An old snapshot must not smuggle names, URLs or references.
            rows[1]["title_names"] = rows[0]["title_names"]
            rows[1]["external_references"] = rows[0]["external_references"]
            path.write_text(json.dumps(rows))
            tables(conn)
            write_all(conn, path)
            self.assertEqual(
                conn.execute(
                    "select distinct external_id from title_catalogue_ids"
                ).fetchall(),
                [("valid",)],
            )
            self.assertEqual(
                conn.execute("select distinct external_id from title_names").fetchall(),
                [("valid",)],
            )
            self.assertEqual(
                conn.execute("select distinct external_id from title_urls").fetchall(),
                [("valid",)],
            )
            self.assertEqual(
                conn.execute(
                    "select target_provider,target_id from title_catalogue_references order by 1"
                ).fetchall(),
                [("anidb", "18736"), ("mal", "58985")],
            )
            stats = catalogue_stats(IMPORTER, path)
            self.assertEqual(
                (
                    stats["observed_candidates"],
                    stats["admitted_anime_ids"],
                    stats["confirmed_readable_ids"],
                    stats["unverified_scope_ids"],
                ),
                (3, 1, 1, 1),
            )
            self.assertEqual(stats["with_external_id"], 1)

    def test_previous_runtime_does_not_grandfather_legacy_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "prior.db"
            path = Path(tmp) / "source.json"
            path.write_text(json.dumps([projected("valid")]))
            with closing(sqlite3.connect(old)) as conn, conn:
                tables(conn)
                write_all(conn, path)
                conn.execute(
                    "INSERT INTO title_catalogue_ids VALUES('animezone','legacy',?)",
                    (DATASET,),
                )
                conn.execute(
                    "INSERT INTO title_names VALUES('animezone','legacy','und','primary','Legacy','legacy',?,'title')",
                    (DATASET,),
                )
                conn.execute(
                    "UPDATE title_names SET source_field=source_field||'|amdb-language:script' WHERE kind='primary' AND external_id='valid'"
                )
                conn.execute(
                    "INSERT INTO title_url_parts VALUES('animezone','legacy','https','animezone.pl','/pl/series/','','1',?,'sitemap','observed')",
                    (DATASET,),
                )
            with sqlite3.connect(":memory:") as conn:
                tables(conn)
                write_all(conn, previous_db=old)
                for table in (
                    "title_catalogue_ids",
                    "title_names",
                    "title_urls",
                    "title_catalogue_references",
                ):
                    self.assertEqual(
                        conn.execute(
                            "select distinct external_id from " + table
                        ).fetchall(),
                        [("valid",)],
                        table,
                    )
                self.assertEqual(
                    conn.execute(
                        "select source_field from title_names where kind='primary'"
                    ).fetchone()[0],
                    "singleSerie.title",
                )

    def test_classification_survives_detail_denial(self):
        calls = []

        def handler(req):
            path = req.url.path
            calls.append(path)
            if path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow:\n")
            if path == "/sitemap.xml":
                return httpx.Response(
                    200,
                    text="<urlset><url><loc>"
                    + address("a")
                    + "</loc></url><url><loc>"
                    + address("b")
                    + "</loc></url><url><loc>"
                    + address("c")
                    + "</loc></url></urlset>",
                )
            if path.endswith("/a"):
                return httpx.Response(200, text=body("a"))
            return httpx.Response(403)

        with (
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as partial,
        ):
            animezone.fetch_titles(client, animezone.ORIGIN + "/sitemap.xml")
        self.assertEqual(partial.exception.failure["reason"], "access_denied")
        self.assertEqual(
            [r["id"] for r in partial.exception.rows if animezone_admitted(r)], ["a"]
        )
        self.assertFalse(any(x.endswith("/c") for x in calls))

    def test_unknown_or_invalid_scope_is_never_an_exception(self):
        for row in (
            {
                "catalogue_scope": {
                    "version": 1,
                    "kind": "WATCHABLE",
                    "typename": "SerieWatchable",
                    "category": [],
                }
            },
            {
                "catalogue_scope": {
                    "version": 1,
                    "kind": "WATCHABLE",
                    "typename": "SerieWatchable",
                    "category": "tv",
                },
                "title_names": None,
            },
        ):
            self.assertFalse(animezone_admitted(row))

    def test_stale_sitemap_card_does_not_block_classification(self):
        def handler(req):
            path = req.url.path
            if path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow:\n")
            if path == "/sitemap.xml":
                return httpx.Response(
                    200,
                    text="<urlset><url><loc>"
                    + address("a")
                    + "</loc></url><url><loc>"
                    + address("b")
                    + "</loc></url></urlset>",
                )
            if path.endswith("/a"):
                return httpx.Response(404)
            return httpx.Response(200, text=body("b"))

        with (
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
        ):
            rows = animezone.fetch_titles(
                client, animezone.ORIGIN + "/sitemap.xml", [projected("a")]
            )
        self.assertEqual([r["id"] for r in rows if animezone_admitted(r)], ["b"])
        self.assertEqual(rows[0]["catalogue_scope"]["status"], "missing_card")
        self.assertNotIn("external_references", rows[0])
