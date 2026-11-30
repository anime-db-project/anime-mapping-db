import sqlite3
from unittest import TestCase

from anime_mapping_db.storage.registry import finalize_registry
from anime_mapping_db.title_names import create_title_names
from anime_mapping_db.collectors.title_catalogues import create_catalogue_tables
from anime_mapping_db.identifier_types import create_identifier_tables
from anime_mapping_db.source_references import create_kodik_tables


class RegistryTests(TestCase):
    def test_unmatched_and_scoped_ids_remain_distinct(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        create_title_names(db)
        create_catalogue_tables(db)
        create_identifier_tables(db)
        create_kodik_tables(db)
        db.executescript("""
            CREATE TABLE nodes(id INTEGER,provider TEXT,external_id TEXT);
            CREATE TABLE conflicts(source_node INTEGER);
            CREATE TABLE entities(entity_id INTEGER,anchor_id INTEGER);
            CREATE TABLE entity_nodes(entity_id INTEGER,node_id INTEGER);
            INSERT INTO title_catalogue_ids VALUES ('anime365','12','test');
            INSERT INTO source_references VALUES ('kodik','serial-1','kinopoisk','23','series_or_title');
        """)
        finalize_registry(db, runtime=True)
        status = dict(db.execute("SELECT provider,status FROM identifier_status"))
        self.assertEqual(status["anime365"], "unmatched")
        self.assertEqual(status["kinopoisk"], "scoped_reference")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0], 0)
