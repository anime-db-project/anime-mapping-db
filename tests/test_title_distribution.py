from __future__ import annotations

import gzip
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anime_mapping_db.database import MappingDatabaseBuilder
from anime_mapping_db.storage.distribution import (
    compact_evidence_database,
    compact_runtime_database,
)
from anime_mapping_db.collectors.title_catalogues import (
    create_catalogue_tables,
    parse_anidb,
    parse_imdb,
    write_catalogue,
)
from anime_mapping_db.title_names import (
    TitleNameResolver,
    create_title_names,
    write_title_names,
)


class TitleDistributionTests(unittest.TestCase):
    def test_anidb_and_imdb_names_only_in_both_distributions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dump = root / "titles.xml.gz"
            with gzip.open(dump, "wt", encoding="utf-8") as out:
                out.write(
                    '<animetitles><anime aid="100">'
                    '<title type="main" xml:lang="x-jat">Example</title>'
                    '<title type="official" xml:lang="ja">例</title>'
                    '<title type="syn" xml:lang="ru">Пример</title>'
                    "</anime></animetitles>"
                )
            rows = parse_anidb(dump)
            self.assertEqual(
                {n["language"] for n in rows[0]["title_names"]},
                {"ja-Latn", "ja", "ru"},
            )
            basics = root / "basics.gz"
            akas = root / "akas.gz"
            with gzip.open(basics, "wt", encoding="utf-8") as out:
                out.write(
                    "tconst\tprimaryTitle\toriginalTitle\tgenres\n"
                    "tt12345\tExample\tExample\tAnimation\n"
                    "tt67890\tNot selected\tNot selected\tDrama\n"
                )
            with gzip.open(akas, "wt", encoding="utf-8") as out:
                out.write(
                    "titleId\ttitle\tlanguage\tisOriginalTitle\n"
                    "tt12345\tBeispiel\tde\t0\n"
                    "tt67890\tUnrelated\ten\t0\n"
                )
            imdb = parse_imdb(basics, akas, {"tt12345"})
            self.assertEqual([r["id"] for r in imdb], ["tt12345"])
            self.assertNotIn("genres", imdb[0])
            inputs = []
            for importer, data in (("titles_anidb", rows), ("titles_imdb", imdb)):
                path = root / (importer + ".json")
                path.write_text(json.dumps(data), encoding="utf-8")
                inputs.append((importer, path))
            with MappingDatabaseBuilder(
                root / "build.db", evidence_path=root / "build-evidence.db"
            ) as builder:
                for conn in (builder.conn, builder.evidence_conn):
                    create_title_names(conn)
                    create_catalogue_tables(conn)
                    for importer, path in inputs:
                        write_catalogue(conn, importer, importer, path)
                        write_title_names(conn, importer, importer, path)
                    conn.commit()
            compact_runtime_database(root / "build.db", root / "runtime.db")
            compact_evidence_database(root / "build-evidence.db", root / "evidence.db")
            with closing(sqlite3.connect(root / "rebuilt-metadata.db")) as conn:
                create_title_names(conn)
                create_catalogue_tables(conn)
                for importer, _ in inputs:
                    write_title_names(
                        conn, importer, importer, None, root / "runtime.db"
                    )
                    write_catalogue(conn, importer, importer, None, root / "runtime.db")
                conn.commit()
            for db in (
                root / "runtime.db",
                root / "evidence.db",
                root / "rebuilt-metadata.db",
            ):
                lookup = TitleNameResolver(db)
                self.assertEqual(len(lookup.names("anidb", "100")), 3)
                self.assertEqual(lookup.search("Beispiel")[0]["external_id"], "tt12345")
                self.assertEqual(
                    lookup.search("Beispiel", language="de", limit=1),
                    lookup.search("Beispiel"),
                )
                self.assertEqual(lookup.search("Beispiel", language="en"), [])
                self.assertEqual(lookup.names("missing", "001"), [])
                with closing(sqlite3.connect(db)) as conn:
                    if db.name == "rebuilt-metadata.db":
                        continue
                    self.assertEqual(
                        conn.execute(
                            "SELECT type FROM sqlite_master WHERE name='title_names'"
                        ).fetchone()[0],
                        "view",
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT COUNT(*) FROM metadata_language_dictionary"
                        ).fetchone()[0],
                        5,
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT COUNT(*) FROM metadata_claim_dictionary"
                        ).fetchone()[0],
                        conn.execute(
                            "SELECT COUNT(*) FROM (SELECT DISTINCT kind,dataset,source_field FROM title_names)"
                        ).fetchone()[0],
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT COUNT(*) FROM metadata_catalogue_identity_sets"
                        ).fetchone()[0],
                        2,
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT COUNT(*) FROM title_catalogue_ids"
                        ).fetchone()[0],
                        2,
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT COUNT(*) FROM title_source_languages WHERE language='de'"
                        ).fetchone()[0],
                        1,
                    )
                    self.assertEqual(
                        conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0], 0
                    )
