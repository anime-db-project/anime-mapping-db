from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from anime_mapping_db.reporting.release_quality import assess


def make_db(path, members, *, highwater, redirects=(), private=False):
    with closing(sqlite3.connect(path)) as c:
        c.executescript("""
        CREATE TABLE nodes(id INTEGER PRIMARY KEY,provider TEXT,external_id TEXT);
        CREATE TABLE entities(entity_id INTEGER PRIMARY KEY,anchor_id INTEGER);
        CREATE TABLE entity_nodes(entity_id INTEGER,node_id INTEGER);
        CREATE TABLE anchor_redirects(old_anchor_id INTEGER,anchor_id INTEGER);
        CREATE TABLE metadata(key TEXT,value TEXT);
        CREATE TABLE title_catalogue_ids(provider TEXT,external_id TEXT,dataset TEXT);
        CREATE TABLE work_formats(provider TEXT,external_id TEXT,format TEXT,dataset TEXT);
        """)
        c.execute(
            "INSERT INTO metadata VALUES('anchor_high_watermark',?)", (str(highwater),)
        )
        c.executemany(
            "INSERT INTO entities VALUES(?,?)",
            [(a, a) for a in sorted(set(m[2] for m in members))],
        )
        for node, (provider, value, anchor) in enumerate(members, 1):
            c.execute("INSERT INTO nodes VALUES(?,?,?)", (node, provider, value))
            c.execute("INSERT INTO entity_nodes VALUES(?,?)", (anchor, node))
            c.execute(
                "INSERT INTO title_catalogue_ids VALUES(?,?,'source')",
                (provider, value),
            )
        c.executemany("INSERT INTO anchor_redirects VALUES(?,?)", redirects)
        if private:
            c.execute("CREATE TABLE work_match_facts(year TEXT,episodes TEXT)")
        c.commit()


class ReleaseQualityTests(unittest.TestCase):
    def test_loss_and_growth_warn_but_do_not_block_intentional_correction(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.db"
            new = root / "new.db"
            members = [("mal", str(i), i) for i in range(1, 31)]
            make_db(old, members, highwater=30, private=True)
            make_db(new, members[:15], highwater=30)
            result = assess(
                new,
                old,
                samples=0,
                manifest={"assets": {"runtime_zstd": {"size": 120}}},
                old_manifest={"assets": {"runtime_zstd": {"size": 100}}},
            )
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["removed_graph_ids"], 15)
            self.assertEqual(
                {w["kind"] for w in result["warnings"]},
                {
                    "graph_namespace_identity_loss",
                    "source_membership_shrink",
                    "runtime_size_growth",
                },
            )

    def test_retired_anchor_reuse_and_private_data_are_hard_errors(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.db"
            new = root / "new.db"
            make_db(old, [("mal", "1", 1)], highwater=3)
            make_db(
                new, [("mal", "99", 1), ("anilist", "11", 2)], highwater=3, private=True
            )
            q = assess(new, old, samples=0)
            self.assertEqual(
                set(q["errors"]),
                {
                    "descriptive_matching_inputs_persisted",
                    "retired_or_previously_allocated_anchor_reused",
                    "anchor_reassigned_without_identity_overlap",
                },
            )

    def test_valid_merge_and_split_with_new_anchor(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.db"
            new = root / "new.db"
            make_db(
                old,
                [("mal", "1", 1), ("anilist", "3", 1), ("kitsu", "9", 2)],
                highwater=2,
            )
            make_db(
                new,
                [("mal", "1", 1), ("kitsu", "9", 1), ("anilist", "3", 3)],
                highwater=3,
                redirects=[(2, 1)],
            )
            q = assess(new, old, samples=0)
            self.assertEqual(q["errors"], [])
            self.assertEqual(q["split_old_groups"], 1)
            self.assertEqual(q["changed_shared_anchor_assignments"], 2)
            self.assertFalse(q["warnings"])

    def test_duplicate_namespace_and_invalid_redirect_detected(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "invalid.db"
            make_db(
                p, [("mal", "1", 1), ("mal", "2", 1)], highwater=1, redirects=[(1, 99)]
            )
            q = assess(p, samples=0)
            self.assertIn("duplicate_namespace_in_amdb_group", q["errors"])
            self.assertIn("invalid_anchor_redirect", q["errors"])
