from unittest import TestCase
from unittest.mock import Mock

from anime_mapping_db.collectors.malsync_native import enrich_animelib_titles


class AnimeLibDetailTests(TestCase):
    def test_native_identity_and_checkpoint(self):
        paced = Mock(requests=0)
        paced.policy.max_requests = 10
        paced.get.return_value.json.return_value = {
            "data": {"id": 1, "eng_name": "Example", "otherNames": ["Alias"]}
        }
        rows = [{"id": "1", "detail_slug": "1--example"}]
        enrich_animelib_titles(paced, "https://example.org/anime", rows, [], 1)
        self.assertEqual(
            {name["field"] for name in rows[0]["title_names"]},
            {"detail.eng_name", "detail.otherNames"},
        )
        current = [{"id": "1", "detail_slug": "1--example"}]
        enrich_animelib_titles(paced, "https://example.org/anime", current, rows, 1)
        self.assertEqual(current, rows)
        paced.get.assert_called_once()

    def test_identity_mismatch_does_not_import(self):
        paced = Mock(requests=0)
        paced.policy.max_requests = 10
        paced.get.return_value.json.return_value = {
            "data": {"id": 2, "eng_name": "Wrong"}
        }
        rows = [{"id": "1", "detail_slug": "1--example"}]
        enrich_animelib_titles(paced, "https://example.org/anime", rows, [], 1)
        self.assertNotIn("title_names", rows[0])
