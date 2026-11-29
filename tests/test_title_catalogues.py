from __future__ import annotations

import unittest

from anime_mapping_db.title_catalogues import (
    language_tag,
    project_anilist,
    project_kitsu,
    project_mal,
    project_shikimori,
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
