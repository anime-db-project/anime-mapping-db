from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.manual_urls import load_manual_urls
from anime_mapping_db.source_links import (
    load_source_links,
    refresh_automatic_source_links,
    valid_resource_url,
)
from anime_mapping_db.title_urls import URLResolver, create_url_tables


class SourceLinksTests(unittest.TestCase):
    def test_links_and_hybrid_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "links.db"
            with closing(sqlite3.connect(db)) as c:
                create_url_tables(c)
                load_manual_urls(c)
                c.execute(
                    "INSERT INTO title_url_parts VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        "onwave",
                        "7",
                        "https",
                        "onwavedub.org",
                        "/anime/",
                        "",
                        "1",
                        "fixture",
                        "url",
                        "observed",
                    ),
                )
                refresh_automatic_source_links(c)
                before = c.execute(
                    "SELECT * FROM source_link_claims ORDER BY 1,2,3,4,5,6,7,8,9"
                ).fetchall()
                refresh_automatic_source_links(c)
                self.assertEqual(
                    before,
                    c.execute(
                        "SELECT * FROM source_link_claims ORDER BY 1,2,3,4,5,6,7,8,9"
                    ).fetchall(),
                )
                self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(
                    c.execute(
                        "SELECT COUNT(*) FROM source_link_urls WHERE url='https://onwavedub.org'"
                    ).fetchone()[0],
                    1,
                )
                c.commit()
            r = URLResolver(db)
            links = r.source_links("onwave")
            self.assertEqual(links, r.source_links("onwave_telegram_topic"))
            self.assertEqual(
                next(x for x in links if x["url"] == "https://onwavedub.org")["basis"],
                "hybrid",
            )
            self.assertTrue(
                all(
                    x["is_primary"] for x in r.source_links("onwave", primary_only=True)
                )
            )
            invites = r.source_links("onwave", link_type="telegram_invite")
            self.assertGreaterEqual(len(invites), 4)
            self.assertTrue(
                all(
                    x["access_type"] == "invite" and x["basis"] == "manual"
                    for x in invites
                )
            )
            self.assertGreaterEqual(
                len(r.source_links("onwave", link_type="social", primary_only=True)), 2
            )
            self.assertEqual(r.source_url("onwave"), "https://onwavedub.org")
            self.assertGreaterEqual(len(r.source_link_evidence("onwave")), len(links))
            self.assertEqual(r.source_links("not_a_real_source"), [])
            with self.assertRaises(ValueError):
                r.source_links("onwave", link_type="invalid")

    def test_invalid_claims_rejected(self):
        with closing(sqlite3.connect(":memory:")) as c:
            create_url_tables(c)
            load_manual_urls(c)
            n = c.execute("SELECT COUNT(*) FROM source_links").fetchone()[0]
            for url in (
                "https://user:pass@example.com",
                "https://127.0.0.1/a",
                "https://example.com/api?token=secret",
                "https://t.me/+abcdefghijk",
                "https://t.me/%2Babcdefghijk",
            ):
                self.assertFalse(valid_resource_url(url))
            config = {
                "providers": {},
                "source_links": {
                    "fixture": [
                        {
                            "type": "telegram_invite",
                            "url": "https://t.me/+abcdefghijk",
                            "access": "invite",
                            "evidence": "not a public source URL",
                        }
                    ]
                },
            }
            with self.assertRaises(ValueError):
                load_source_links(c, config)
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM source_links").fetchone()[0], n
            )

    def test_audited_origins_and_configured_datasets(self):
        with closing(sqlite3.connect(":memory:")) as c:
            create_url_tables(c)
            load_manual_urls(c)
            c.executemany(
                "INSERT INTO title_url_parts VALUES(?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        "sovetromantica",
                        "7",
                        scheme,
                        "sovetromantica.com",
                        "/anime/",
                        "",
                        "1",
                        "fixture",
                        "url",
                        "observed",
                    )
                    for scheme in ("http", "https")
                ],
            )
            refresh_automatic_source_links(c)
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM source_links WHERE source='sovetromantica' "
                    "AND url IN ('http://sovetromantica.com','https://sovetromantica.com')"
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM title_url_parts").fetchone()[0],
                2,
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM source_links WHERE source='soruly_chinese' "
                    "AND link_type='dataset' AND url LIKE 'https://raw.githubusercontent.com/%'"
                ).fetchone()[0],
                1,
            )
            self.assertGreater(
                c.execute(
                    "SELECT COUNT(*) FROM source_links WHERE source='animezone' "
                    "AND link_type='dataset' AND url LIKE '%/sitemap.xml'"
                ).fetchone()[0],
                0,
            )
            self.assertTrue(
                c.execute(
                    "SELECT 1 FROM source_links WHERE source='animeone' "
                    "AND url='https://t.me/animeon_bot'"
                ).fetchone()
            )
            for source, kind, url in (
                ("animeon", "website", "https://animeon.cc"),
                ("animeon", "legacy", "https://v1.animeon.co"),
                ("animeon", "legacy", "https://v2.animeon.co"),
                ("animeon", "mirror", "https://v3.animeon.co"),
                ("animeon", "mirror", "https://v4.animeon.co"),
                ("animeone", "website", "https://animeone.click"),
            ):
                self.assertIsNotNone(
                    c.execute(
                        "SELECT 1 FROM source_links WHERE source=? AND link_type=? AND url=?",
                        (source, kind, url),
                    ).fetchone()
                )
            self.assertIsNone(
                c.execute(
                    "SELECT 1 FROM source_links WHERE source='animeon' "
                    "AND url IN ('https://animeon.ru','https://animeon.click','https://animeon.cloud','https://animeone.click')"
                ).fetchone()
            )
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_empty_legacy_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "old.db"
            with closing(sqlite3.connect(db)):
                pass
            self.assertEqual(URLResolver(db).source_links("onwave"), [])
