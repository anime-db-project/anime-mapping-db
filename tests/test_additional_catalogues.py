import unittest

from anime_mapping_db.collectors.title_catalogues import (
    project_animethemes,
    project_bangumi,
    project_hikka,
    project_simkl,
    project_tmdb,
)


class AdditionalCataloguesTests(unittest.TestCase):
    def test_bangumi_aliases(self):
        row = project_bangumi(
            {
                "id": 1,
                "name": "Example",
                "name_cn": "示例",
                "infobox": "|别名={\n[English|Alias]\n}\n",
            }
        )
        self.assertEqual(row["id"], "1")
        self.assertEqual(
            {name["name"] for name in row["title_names"]}, {"Example", "示例", "Alias"}
        )

    def test_hikka_names(self):
        row = project_hikka({"slug": "example-1", "mal_id": 12, "title_ua": "Назва"})
        self.assertEqual(row["mal"], "12")
        self.assertEqual(row["title_names"][0]["language"], "uk")

    def test_themes_conflicting_ids(self):
        row = project_animethemes(
            {
                "id": 1,
                "name": "Example",
                "resources": [
                    {"site": "AniList", "external_id": 4},
                    {"site": "AniList", "external_id": 5},
                ],
            }
        )
        self.assertNotIn("anilist", row)
        self.assertEqual(row["external_references"]["anilist"], ["4", "5"])

    def test_simkl_and_tmdb(self):
        row = project_simkl({"ids": {"simkl": 1, "mal": 2}, "en_title": "Example"})
        self.assertEqual(row["mal"], "2")
        self.assertEqual(
            project_tmdb("tmdb_tv", {"id": 1, "name": "Example"})["id"], "1"
        )
