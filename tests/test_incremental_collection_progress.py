from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors import anilist, anisearch
from anime_mapping_db.config import SOURCE_SPECS
from anime_mapping_db.pipeline.collection import assemble, collect_one, source_key
from anime_mapping_db.pipeline.collection_failures import PartialCatalogue
from anime_mapping_db.pipeline.snapshots import load_snapshot


def media(ids):
    return {
        "data": {
            "Page": {
                "pageInfo": {"hasNextPage": False},
                "media": [
                    {"id": i, "idMal": i + 100, "title": {"english": f"Title {i}"}}
                    for i in ids
                ],
            }
        }
    }


class IncrementalProgressTests(unittest.TestCase):
    def test_anilist_uses_only_seeded_ids(self):
        requests = []

        def handler(req):
            request = json.loads(req.content)
            self.assertIn("id_in:$ids", request["query"])
            self.assertIn("Page(page:1,perPage:50)", request["query"])
            ids = request["variables"]["ids"]
            requests.append(ids)
            return httpx.Response(200, json=media(ids))

        with (
            patch(
                "anime_mapping_db.collectors.anilist.known_ids",
                return_value={str(i) for i in range(1, 102)},
            ),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
        ):
            rows = anilist.fetch_titles(client, "https://graphql.anilist.co")
        self.assertEqual([len(x) for x in requests], [50, 50, 1])
        self.assertEqual(len(rows), 101)
        self.assertEqual({row["id"] for row in rows}, {str(i) for i in range(1, 102)})

    def test_anilist_rejects_unrequested_ids(self):
        with (
            patch("anime_mapping_db.collectors.anilist.known_ids", return_value={"1"}),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, json=media([2]))
                )
            ) as client,
            self.assertRaisesRegex(ValueError, "identity mismatch"),
        ):
            anilist.fetch_known_titles(client, "https://graphql.anilist.co")

    def test_anilist_partial_then_resume(self):
        requested = []

        def handler(req):
            ids = json.loads(req.content)["variables"]["ids"]
            requested.append(ids)
            if len(requested) > 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json=media(ids))

        seeds = {str(i) for i in range(1, 101)}
        old = [{"id": "200", "title_names": []}]
        with (
            patch("anime_mapping_db.collectors.anilist.known_ids", return_value=seeds),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as failure,
        ):
            anilist.fetch_known_titles(client, "https://graphql.anilist.co", old)
        self.assertEqual(failure.exception.failure["reason"], "rate_limited")
        self.assertEqual(len(failure.exception.rows), 51)
        resumed = []

        def resume(req):
            ids = json.loads(req.content)["variables"]["ids"]
            resumed.append(ids)
            return httpx.Response(200, json=media(ids))

        with (
            patch("anime_mapping_db.collectors.anilist.known_ids", return_value=seeds),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(resume)) as client,
        ):
            rows = anilist.fetch_known_titles(
                client, "https://graphql.anilist.co", failure.exception.rows
            )
        self.assertEqual(resumed[0], list(range(51, 101)))
        self.assertEqual(len(rows), 101)

    def test_anisearch_stops_and_keeps_verified_rows(self):
        calls = []

        def handler(req):
            calls.append(req.url.path)
            if req.url.path.endswith("/1/full"):
                return httpx.Response(
                    200, json={"results": [{"id": 1, "title": "One"}]}
                )
            return httpx.Response(429, headers={"Retry-After": "0"})

        with (
            patch(
                "anime_mapping_db.collectors.anisearch.known_ids",
                return_value={"1", "2", "3"},
            ),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(PartialCatalogue) as failure,
        ):
            anisearch.fetch_anisearch(client, [{"id": "4", "title_names": []}])
        self.assertEqual({r["id"] for r in failure.exception.rows}, {"1", "4"})
        self.assertEqual(len(calls), 3)
        self.assertFalse(any(x.endswith("/3/full") for x in calls))

    def test_partial_snapshot_persists_and_is_not_reported_successful(self):
        spec = next(s for s in SOURCE_SPECS if s.importer == "titles_anilist")
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.dict(
                os.environ, {"MAPPINGS_ANILIST_TITLES_PERMISSION_CONFIRMED": "1"}
            ),
        ):
            root = Path(temporary)
            snapshots = root / "snapshots"
            parts = root / "parts"
            part = parts / f"mapping-source-{source_key(spec)}"
            rows = [{"id": "1", "title_names": [], "mal": "101"}]
            request = httpx.Request("POST", spec.url)
            error = httpx.HTTPStatusError(
                "limit", request=request, response=httpx.Response(429, request=request)
            )

            def interrupted(_spec, target, **kwargs):
                target.write_text(json.dumps(rows))
                raise PartialCatalogue(rows, error)

            with patch(
                "anime_mapping_db.pipeline.snapshots._download", side_effect=interrupted
            ):
                collect_one(part, spec)
            manifest = assemble(snapshots, parts, (spec,))
            self.assertEqual(len(manifest["sources"]), 1)
            report = json.loads((snapshots / "collection-report.json").read_text())[
                "sources"
            ][0]
            self.assertEqual(report["status"], "partial")
            self.assertTrue(report["partial_snapshot"])
            self.assertIsNone(report["last_success_at"])
            self.assertEqual(report["failure"]["reason"], "rate_limited")
            self.assertEqual(
                report["catalogue"]["coverage_basis"], "known_id_enrichment"
            )
            self.assertEqual(report["catalogue"]["native_ids"], 1)
            self.assertIn(spec.name, load_snapshot(snapshots, (spec,)))
            shutil.rmtree(part)
            collect_one(part, spec, deferred=True)
            assemble(snapshots, parts, (spec,))
            report = json.loads((snapshots / "collection-report.json").read_text())[
                "sources"
            ][0]
            self.assertTrue(report["partial_snapshot"])
            self.assertIsNone(report["last_success_at"])
            self.assertEqual(report["failure"]["reason"], "rate_limited")
            shutil.rmtree(part)

            def complete(_spec, target, **kwargs):
                prior = kwargs["previous_path"]
                self.assertEqual(json.loads(prior.read_text()), rows)
                target.write_text(
                    json.dumps(rows + [{"id": "2", "title_names": [], "mal": "102"}])
                )

            with patch(
                "anime_mapping_db.pipeline.snapshots._download", side_effect=complete
            ):
                collect_one(part, spec, previous_directory=snapshots)
            assemble(snapshots, parts, (spec,))
            report = json.loads((snapshots / "collection-report.json").read_text())[
                "sources"
            ][0]
            self.assertEqual(report["status"], "updated")
            self.assertFalse(report["partial_snapshot"])
            self.assertIsNotNone(report["last_success_at"])
            self.assertEqual(report["catalogue"]["native_ids"], 2)

    def test_access_denial_not_a_partial_success(self):
        seeds = {str(i) for i in range(1, 52)}
        calls = []

        def handler(req):
            ids = json.loads(req.content)["variables"]["ids"]
            calls.append(ids)
            if len(calls) > 1:
                return httpx.Response(403)
            return httpx.Response(200, json=media(ids))

        with (
            patch("anime_mapping_db.collectors.anilist.known_ids", return_value=seeds),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
            self.assertRaises(httpx.HTTPStatusError),
        ):
            anilist.fetch_known_titles(client, "https://graphql.anilist.co")
        self.assertEqual(len(calls), 2)
