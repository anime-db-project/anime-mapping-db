from __future__ import annotations

import os
import subprocess
import sys
import unittest


class MediaIndexOptInTests(unittest.TestCase):
    def test_media_index_is_explicitly_opt_in(self) -> None:
        code = (
            "from anime_mapping_db.config import SOURCE_SPECS; "
            "print(int(any(s.importer == 'media_index' for s in SOURCE_SPECS)))"
        )
        for value, expected in ((None, "0"), ("", "0"), ("0", "0"), ("1", "1")):
            with self.subTest(value=value):
                env = os.environ.copy()
                env.pop("MAPPINGS_ENABLE_MEDIA_INDEX", None)
                if value is not None:
                    env["MAPPINGS_ENABLE_MEDIA_INDEX"] = value
                actual = subprocess.check_output(
                    [sys.executable, "-c", code], env=env, text=True
                )
                self.assertEqual(actual.strip(), expected)
