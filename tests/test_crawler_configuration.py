from __future__ import annotations

import json
import unittest
from importlib.resources import files

from anime_mapping_db.collectors.crawler_policy import load_policy
from anime_mapping_db.config import SOURCE_SPECS, ROOT_DIR


class CrawlerConfigurationTests(unittest.TestCase):
    def test_all_packaged_policies_are_valid(self):
        policies = json.loads(
            files("anime_mapping_db.config")
            .joinpath("crawler_sources.json")
            .read_text(encoding="utf-8")
        )
        for source in policies:
            with self.subTest(source=source):
                policy = load_policy(source)
                self.assertGreater(policy.max_requests, 0)
                self.assertLessEqual(policy.per_minute, 60 * policy.per_second)
                self.assertLessEqual(policy.per_hour, 60 * policy.per_minute)
        self.assertEqual(load_policy("animeon").per_hour, 1150)
        self.assertEqual(load_policy("titles_kitsu").per_hour, 1150)
        self.assertEqual(load_policy("titles_shikimori").per_minute, 30)
        self.assertTrue((ROOT_DIR / "pyproject.toml").is_file())
        self.assertEqual(len({s.name for s in SOURCE_SPECS}), len(SOURCE_SPECS))
