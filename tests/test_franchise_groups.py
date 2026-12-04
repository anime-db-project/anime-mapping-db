from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.aniliberty import (
    FRANCHISES_URL,
    fetch_franchise_titles,
)
from anime_mapping_db.collectors.proxer import fetch_proxer
from anime_mapping_db.config import SOURCE_SPECS, source_preflight
from anime_mapping_db.franchise_groups import (
    materialize_franchise_groups,
    create_franchise_group_views,
    seed_id,
)
from anime_mapping_db.pipeline.collection import collect_one, assemble, source_key
from anime_mapping_db.pipeline.snapshots import collect, load_snapshot
from anime_mapping_db.work_catalogue import (
    WorkResolver,
    create_work_tables,
    create_work_views,
    write_work_catalogue,
    import_existing_structure,
)


class ProxerSuspensionTests(unittest.TestCase):
    def test_suspension_retains_snapshot_without_network(self):
        spec = next(s for s in SOURCE_SPECS if s.importer == "titles_proxer")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            part = root / "parts" / f"mapping-source-{source_key(spec)}"
            directory = root / "snapshots"

            def fixture_download(_spec, target, **kwargs):
                target.write_text(json.dumps([{"id": "123", "title_names": []}]))

            with (
                patch(
                    "anime_mapping_db.pipeline.collection.source_preflight",
                    return_value=None,
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots.source_preflight",
                    return_value=None,
                ),
                patch(
                    "anime_mapping_db.pipeline.snapshots._download",
                    side_effect=fixture_download,
                ),
            ):
                collect_one(part, spec)
            old = assemble(directory, root / "parts", (spec,))
            self.assertEqual(len(old["sources"]), 1)
            with (
                patch.dict(
                    "os.environ",
                    {
                        "MAPPINGS_ENABLE_PROXER_TITLES": "1",
                        "MAPPINGS_PROXER_API_KEY": "fixture",
                        "MAPPINGS_PROXER_TITLES_PERMISSION_CONFIRMED": "1",
                    },
                    clear=True,
                ),
                patch("anime_mapping_db.pipeline.snapshots._download") as download,
            ):
                self.assertEqual(source_preflight(spec), "source_suspended")
                collect_one(part, spec)
                new = assemble(directory, root / "parts", (spec,))
                self.assertEqual(new["sources"], old["sources"])
                report = json.loads((directory / "collection-report.json").read_text())[
                    "sources"
                ][0]
                self.assertEqual(report["status"], "source_suspended")
                self.assertEqual(report["retention_reason"], "source_suspended")
                self.assertEqual(
                    load_snapshot(directory, (spec,))[spec.name]["sha256"],
                    old["sources"][0]["sha256"],
                )
                collect(directory, (spec,))
                download.assert_not_called()
                self.assertEqual(
                    load_snapshot(directory, (spec,))[spec.name]["sha256"],
                    old["sources"][0]["sha256"],
                )
                with httpx.Client(
                    transport=httpx.MockTransport(
                        lambda req: self.fail("unexpected Proxer request")
                    )
                ) as client:
                    with self.assertRaisesRegex(ValueError, "suspended"):
                        fetch_proxer(client, spec.url)


class FranchiseTests(unittest.TestCase):
    def test_aniliberty_franchise_metadata_only(self):
        fid = "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12
        mids = [
            "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "cccccccc-cccc-cccc-cccc-cccccccccccc",
        ]
        requests = []

        def respond(req):
            requests.append(req)
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nDisallow:\n")
            if req.url.path == "/api/v1/anime/franchises":
                return httpx.Response(200, json=[{"id": fid}])
            self.assertEqual(req.url.path, "/api/v1/anime/franchises/" + fid)
            self.assertIn("franchise_releases.id", req.url.params["include"])
            return httpx.Response(
                200,
                json={
                    "id": fid,
                    "name": "Пример",
                    "name_english": "Example",
                    "franchise_releases": [
                        {
                            "id": m,
                            "franchise_id": fid,
                            "release_id": i + 1,
                            "sort_order": i + 1,
                            "release": {"description": "not retained"},
                        }
                        for i, m in enumerate(mids)
                    ],
                },
            )

        with (
            patch.dict(
                "os.environ",
                {"MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED": "1"},
                clear=True,
            ),
            patch("anime_mapping_db.collectors.crawler_policy.PacedClient._pace"),
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
        ):
            rows = fetch_franchise_titles(client, FRANCHISES_URL)
        self.assertEqual(len(requests), 3)
        self.assertEqual(rows[0]["id"], fid)
        self.assertEqual(rows[0]["title_names"], [])
        self.assertNotIn("description", json.dumps(rows))
        self.assertEqual(rows[0]["work_relations"][1]["membership"]["id"], mids[1])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.json"
            path.write_text(json.dumps(rows))
            with closing(sqlite3.connect(":memory:")) as c:
                create_work_tables(c)
                write_work_catalogue(c, "titles_aniliberty_franchises", "fixture", path)
                self.assertEqual(
                    c.execute("SELECT COUNT(*) FROM work_relation_claims").fetchone()[
                        0
                    ],
                    6,
                )
                self.assertEqual(
                    c.execute(
                        "SELECT target_id FROM work_relation_claims WHERE provider='aniliberty_franchise_membership' AND external_id=? AND relation='membership_release'",
                        (mids[1],),
                    ).fetchone(),
                    ("2",),
                )
                self.assertEqual(
                    c.execute(
                        "SELECT name FROM work_entity_names WHERE provider='aniliberty_franchise' AND language='ru'"
                    ).fetchone(),
                    ("Пример",),
                )

    def test_stable_group_aliases_and_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "works.db"
            with closing(sqlite3.connect(db)) as c:
                c.executescript("""
                    CREATE TABLE nodes(id INTEGER PRIMARY KEY,provider TEXT,external_id TEXT);
                    CREATE TABLE entities(entity_id INTEGER PRIMARY KEY,anchor_id INTEGER);
                    CREATE TABLE entity_nodes(entity_id INTEGER,node_id INTEGER);
                    CREATE TABLE conflicts(source_node INTEGER,target_provider TEXT);
                    CREATE TABLE title_catalogue_ids(provider TEXT,external_id TEXT,dataset TEXT);
                """)
                for i in range(1, 4):
                    c.execute("INSERT INTO entities VALUES (?,?)", (i, i * 10))
                    for j, p in enumerate(("animeon", "aniliberty")):
                        n = i * 10 + j
                        c.execute("INSERT INTO nodes VALUES (?,?,?)", (n, p, str(i)))
                        c.execute("INSERT INTO entity_nodes VALUES (?,?)", (i, n))
                create_work_tables(c)

                def franchise(p, id, title_source, members, name):
                    c.executemany(
                        "INSERT INTO work_relation_claims VALUES(?,?,?,?,?,?,?,?)",
                        [
                            (
                                p,
                                id,
                                "has_member",
                                title_source,
                                str(i),
                                "",
                                "fixture",
                                "franchise.id",
                            )
                            for i in members
                        ],
                    )
                    c.execute(
                        "INSERT INTO work_entity_names VALUES(?,?,?,?,?,?,?,?)",
                        (
                            p,
                            id,
                            "en",
                            "primary",
                            name,
                            name.casefold(),
                            "fixture",
                            "name",
                        ),
                    )

                franchise("animeon_franchise", "a", "animeon", [1, 2], "Naruto")
                create_work_views(c)
                self.assertEqual(
                    materialize_franchise_groups(c), {"groups": 1, "cross_source": 0}
                )
                create_franchise_group_views(c)
                c.commit()
                keya = "franchise:animeon_franchise:a"
                keyb = "franchise:aniliberty_franchise:b"
                original = seed_id(keya)
                r = WorkResolver(db)
                self.assertEqual(r.franchise_group(keya), original)
                prior = Path(tmp) / "prior.db"
                with closing(sqlite3.connect(prior)) as p:
                    c.backup(p)
                franchise("aniliberty_franchise", "b", "aniliberty", [1, 2], "Naruto")
                self.assertEqual(
                    materialize_franchise_groups(c, prior),
                    {"groups": 1, "cross_source": 1},
                )
                c.commit()
                self.assertEqual(r.franchise_group(keyb), original)
                self.assertEqual(r.franchise_group(seed_id(keyb)), original)
                self.assertEqual(
                    {row["anchor_id"] for row in r.group_members(original)}, {10, 20}
                )
                # A non-identical or incomplete member set cannot remain consolidated.
                c.execute(
                    "INSERT INTO work_relation_claims VALUES('aniliberty_franchise','b','has_member','aniliberty','3','','fixture','franchise.id')"
                )
                self.assertEqual(
                    materialize_franchise_groups(c, prior),
                    {"groups": 2, "cross_source": 0},
                )
                c.commit()
                self.assertEqual(r.franchise_group(keya), original)
                self.assertEqual(r.franchise_group(keyb), seed_id(keyb))
                c.execute(
                    "DELETE FROM work_relation_claims WHERE provider='aniliberty_franchise' AND external_id='b' AND target_id='3'"
                )
                franchise("aniliberty_franchise", "c", "aniliberty", [1, 2], "Naruto")
                self.assertEqual(
                    materialize_franchise_groups(c, prior),
                    {"groups": 3, "cross_source": 0},
                )
                c.execute(
                    "DELETE FROM work_relation_claims WHERE provider='aniliberty_franchise' AND external_id='c'"
                )
                c.execute(
                    "DELETE FROM work_entity_names WHERE provider='aniliberty_franchise' AND external_id='c'"
                )
                c.execute("INSERT INTO conflicts VALUES(10,'mal')")
                self.assertEqual(
                    materialize_franchise_groups(c, prior),
                    {"groups": 2, "cross_source": 0},
                )
