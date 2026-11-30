from __future__ import annotations

import unittest
from unittest.mock import patch

import httpx

from anime_mapping_db.collectors.crawler_policy import PacedClient, load_policy

from anime_mapping_db.collectors.title_catalogues import (
    language_tag,
    project_anilist,
    project_kitsu,
    project_mal,
    project_shikimori,
    wikidata_entities,
)


class TitleCatalogueTests(unittest.TestCase):
    def test_fields_and_languages(self):
        item = project_mal(
            {
                "id": 40748,
                "title": "Jujutsu Kaisen",
                "alternative_titles": {
                    "en": "Jujutsu Kaisen",
                    "ja": "呪術廻戦",
                    "synonyms": ["JJK"],
                },
                "synopsis": "discard",
            }
        )
        self.assertEqual(item["id"], "40748")
        self.assertNotIn("synopsis", item)
        self.assertEqual(
            {name["language"] for name in item["title_names"]}, {"en", "ja", "und"}
        )
        self.assertEqual(
            project_shikimori({"id": 40748, "malId": 40748})["mal"], "40748"
        )
        anime = project_anilist(
            {"id": 1, "title": {"native": "中文", "romaji": "Example"}}
        )
        self.assertEqual(
            {name["language"] for name in anime["title_names"]}, {"ja-Latn", "und"}
        )
        self.assertEqual(language_tag("en_jp"), "ja-Latn")
        self.assertEqual(language_tag("pt_br"), "pt-BR")
        self.assertEqual(language_tag("x-jat"), "ja-Latn")

    def test_kitsu_mapping_association(self):
        item = {
            "id": "1",
            "attributes": {"titles": {"en_jp": "Example"}},
            "relationships": {"mappings": {"data": [{"type": "mappings", "id": "2"}]}},
        }
        data = {
            ("mappings", "2"): {
                "attributes": {"externalSite": "myanimelist/anime", "externalId": "42"}
            },
            ("mappings", "3"): {
                "attributes": {"externalSite": "myanimelist/anime", "externalId": "43"}
            },
        }
        self.assertEqual(project_kitsu(item, data)["mal"], "42")

    def test_wikidata_maxlag_retry(self):
        requests = []

        def respond(request):
            requests.append(request)
            self.assertEqual(request.url.params["maxlag"], "5")
            if len(requests) == 1:
                return httpx.Response(
                    200,
                    headers={"Retry-After": "5"},
                    json={"error": {"code": "maxlag"}},
                )
            return httpx.Response(200, json={"entities": {"Q1": {"id": "Q1"}}})

        with (
            httpx.Client(transport=httpx.MockTransport(respond)) as client,
            patch("anime_mapping_db.collectors.crawler_policy.time.sleep"),
            patch("anime_mapping_db.collectors.title_catalogues.time.sleep"),
        ):
            paced = PacedClient(client, load_policy("titles_wikidata"))
            self.assertEqual(wikidata_entities(paced, ["Q1"])["Q1"]["id"], "Q1")
        self.assertEqual(len(requests), 2)
