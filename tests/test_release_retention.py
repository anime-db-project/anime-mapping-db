import unittest
from scripts.prune_releases import plan, require_complete, REQUIRED_ASSETS


def release(i, *, draft=False, pre=False, tag=None):
    return {
        "id": i,
        "tag_name": tag or f"v2026.11.01.{i}",
        "draft": draft,
        "prerelease": pre,
        "published_at": f"2026-11-01T00:{i:02d}:00Z",
        "assets": [
            {"name": name, "size": 1, "state": "uploaded"} for name in REQUIRED_ASSETS
        ],
    }


class RetentionTests(unittest.TestCase):
    def test_retains_ten_by_publish_date_not_input_order_or_tag(self):
        releases = [release(i) for i in range(1, 16)]
        releases += [
            release(20, draft=True),
            release(21, pre=True),
            release(22, tag="manual"),
        ]
        kept, deleted = plan(list(reversed(releases)), 15)
        self.assertEqual({r["id"] for r in kept}, set(range(6, 16)))
        self.assertEqual({r["id"] for r in deleted}, set(range(1, 6)))

    def test_pinned_latest_stays_inside_cap(self):
        kept, deleted = plan([release(i) for i in range(1, 16)], 1)
        self.assertEqual(len(kept), 10)
        self.assertIn(1, {r["id"] for r in kept})
        self.assertNotIn(1, {r["id"] for r in deleted})

    def test_incomplete_latest_fails_closed(self):
        r = release(1)
        require_complete(r)
        r["assets"].pop()
        with self.assertRaisesRegex(RuntimeError, "missing uploaded assets"):
            require_complete(r)

    def test_manifest_validation_before_any_deletion(self):
        from scripts.prune_releases import verify_manifest

        r = release(1)
        manifest = {
            "release_tag": r["tag_name"],
            "assets": {"runtime": {"name": "mappings.db", "size": 1, "sha256": "abc"}},
        }
        verify_manifest(r, manifest)
        manifest["assets"]["runtime"]["size"] = 2
        with self.assertRaisesRegex(RuntimeError, "differs from manifest"):
            verify_manifest(r, manifest)
