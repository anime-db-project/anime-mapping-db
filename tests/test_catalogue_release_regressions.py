import unittest
from unittest.mock import patch
import httpx
from anime_mapping_db.collectors import anilist, simkl
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    CollectionFailure,
)


class ReleaseRegressions(unittest.TestCase):
    def test_simkl_redirect_preserves_progress_without_following(self):
        calls = []

        def respond(req):
            calls.append(req.url.path)
            if req.url.path.endswith("/1"):
                return httpx.Response(200, json={"ids": {"simkl": 1}, "title": "One"})
            return httpx.Response(
                302, headers={"Location": "https://other.invalid/anime/3"}
            )

        with (
            patch.object(simkl, "known_ids", return_value={"1", "2", "3"}),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(
                transport=httpx.MockTransport(respond), follow_redirects=False
            ) as c,
            self.assertRaises(PartialCatalogue) as failure,
        ):
            simkl.fetch_titles(c, "https://api.simkl.com/anime")
        self.assertEqual([r["id"] for r in failure.exception.rows], ["1"])
        self.assertEqual(failure.exception.failure["http_status"], 302)
        self.assertEqual(calls, ["/anime/1", "/anime/2"])

    def test_anilist_graphql_error_preserves_verified_batches(self):
        calls = []

        def respond(req):
            calls.append(req)
            if len(calls) == 1:
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "Page": {
                                "pageInfo": {"hasNextPage": False},
                                "media": [{"id": 1, "title": {"romaji": "One"}}],
                            }
                        }
                    },
                )
            return httpx.Response(
                200, json={"errors": [{"message": "private response details"}]}
            )

        with (
            patch.object(
                anilist, "known_ids", return_value={str(i) for i in range(1, 52)}
            ),
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            httpx.Client(transport=httpx.MockTransport(respond)) as c,
            self.assertRaises(PartialCatalogue) as failure,
        ):
            anilist.fetch_known_titles(c, "https://graphql.anilist.co")
        self.assertEqual([r["id"] for r in failure.exception.rows], ["1"])
        self.assertEqual(failure.exception.failure["reason"], "graphql_response_error")
        self.assertNotIn("private", str(failure.exception.failure))

    def test_anilist_first_graphql_error_is_not_partial(self):
        with (
            patch.object(anilist, "known_ids", return_value={"1"}),
            httpx.Client(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(
                        200, json={"errors": [{"message": "secret"}]}
                    )
                )
            ) as c,
            self.assertRaises(CollectionFailure) as failure,
        ):
            anilist.fetch_known_titles(c, "https://graphql.anilist.co")
        self.assertEqual(failure.exception.reason, "graphql_response_error")
