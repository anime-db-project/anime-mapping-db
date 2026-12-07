"""Sparse reverse lookup for title URLs whose native ID is not in the path."""

from anime_mapping_db.storage.identity_storage import _assert_same, identity_fk_parent


def compact_url_reverse(conn):
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_url_parts_packed' AND type='table'"
    ).fetchone():
        return
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_url_literal_lookup'"
    ).fetchone():
        return
    # Embedded paths already have a direct reverse lookup: extract the ID
    # and find the existing packed primary key. Only literal paths need the
    # origin/path -> identity index. Keep provenance in the original table.
    conn.execute("SAVEPOINT compact_url_reverse")
    try:
        conn.execute(f"""CREATE TABLE title_url_literal_lookup(
            url_origin_id INTEGER NOT NULL REFERENCES metadata_url_origin_dictionary(id),
            url_path_id INTEGER NOT NULL REFERENCES metadata_url_path_dictionary(id),
            identity_id INTEGER NOT NULL REFERENCES {identity_fk_parent(conn)}(id),
            PRIMARY KEY(url_origin_id,url_path_id,identity_id)) WITHOUT ROWID""")
        literal = """SELECT DISTINCT u.url_origin_id,u.url_path_id,u.identity_id
            FROM title_url_parts_packed u
            JOIN metadata_url_path_dictionary p ON p.id=u.url_path_id
            WHERE p.embedded='0'"""
        conn.execute("INSERT INTO title_url_literal_lookup " + literal)
        _assert_same(
            conn,
            literal,
            "SELECT * FROM title_url_literal_lookup",
            "literal URL lookup",
        )
        conn.execute("DROP INDEX IF EXISTS title_url_parts_packed_reverse")
    except BaseException:
        conn.execute("ROLLBACK TO compact_url_reverse")
        raise
    finally:
        conn.execute("RELEASE compact_url_reverse")
