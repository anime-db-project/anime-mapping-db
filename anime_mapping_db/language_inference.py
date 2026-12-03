"""Conservative effective language labels; preserve the source's unknown claim."""

from __future__ import annotations

import sqlite3
import unicodedata
from collections import Counter
from functools import lru_cache

MARKER = "|amdb-language:"
# A label here is an inference, not an assertion from the reporting source.
RULES = frozenset({"identity", "anchor", "script", "field"})


def original_claim(language: str, field: str) -> tuple[str, str]:
    base, separator, rule = field.rpartition(MARKER)
    if separator and rule in RULES:
        return "und", base
    return language, field


@lru_cache(maxsize=16384)
def script_language(name: str) -> str:
    """Only distinctive writing systems; Han-only/Latin/Cyrillic stay unknown."""
    scripts = set()
    for ch in unicodedata.normalize("NFKC", name):
        if not unicodedata.category(ch).startswith("L"):
            continue
        label = unicodedata.name(ch, "")
        if label.startswith(("HIRAGANA", "KATAKANA")):
            scripts.add("kana")
        elif label.startswith(("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH")):
            scripts.add("han")
        elif label.startswith("HANGUL"):
            scripts.add("ko")
        elif label.startswith("LATIN"):
            scripts.add("latin")
        elif label.startswith("CYRILLIC"):
            scripts.add("cyrillic")
        else:
            scripts.add(
                next(
                    (
                        lang
                        for prefix, lang in (
                            ("GREEK", "el"),
                            ("HEBREW", "he"),
                            ("THAI", "th"),
                            ("ARMENIAN", "hy"),
                            ("GEORGIAN", "ka"),
                        )
                        if label.startswith(prefix)
                    ),
                    "other",
                )
            )
    if "kana" in scripts and scripts <= {"kana", "han", "latin"}:
        return "ja"
    if "ko" in scripts and scripts <= {"ko", "han", "latin"}:
        return "ko"
    if len(scripts) == 1 and (lang := next(iter(scripts))) in {
        "el",
        "he",
        "th",
        "hy",
        "ka",
    }:
        return lang
    return "und"


def infer_title_languages(conn: sqlite3.Connection) -> dict[str, int]:
    """Rewrite only unknown labels, with reversible rule attribution.

    Compare exact text (not transliterations/fuzzy similarity) within the same
    source identity, then within an already materialized AMDB group. Conflicting
    explicit labels block inference. No graph links are created or changed.
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='title_names' AND type='table'"
    ).fetchone():
        return {}
    conn.execute("SAVEPOINT infer_title_languages")
    try:
        # Re-evaluate old inferred labels rather than treating them as proof.
        conn.execute(
            """CREATE TEMP TABLE lang_reset AS
            SELECT provider,external_id,'und' AS language,kind,name,normalized_name,dataset,
                substr(source_field,1,instr(source_field,?)-1) AS source_field
            FROM title_names WHERE source_field LIKE ?""",
            (MARKER, "%" + MARKER + "%"),
        )
        conn.execute(
            "DELETE FROM title_names WHERE source_field LIKE ?", ("%" + MARKER + "%",)
        )
        conn.execute("INSERT OR IGNORE INTO title_names SELECT * FROM lang_reset")
        conn.execute("DROP TABLE lang_reset")
        conn.execute("""CREATE TEMP TABLE lang_identity AS
            SELECT provider,external_id,name,MIN(language) AS language,COUNT(DISTINCT language) AS votes
            FROM title_names WHERE language<>'und' GROUP BY provider,external_id,name""")
        conn.execute(
            "CREATE UNIQUE INDEX temp.lang_identity_key ON lang_identity(provider,external_id,name)"
        )
        anchors = all(
            conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone()
            for t in ("nodes", "entity_nodes")
        )
        if anchors:
            conn.execute("""CREATE TEMP TABLE lang_anchor AS
                SELECT en.entity_id,t.name,MIN(t.language) AS language,COUNT(DISTINCT t.language) AS votes
                FROM title_names t JOIN nodes n USING(provider,external_id)
                JOIN entity_nodes en ON en.node_id=n.id WHERE t.language<>'und'
                GROUP BY en.entity_id,t.name""")
            conn.execute(
                "CREATE UNIQUE INDEX temp.lang_anchor_key ON lang_anchor(entity_id,name)"
            )
            join = """LEFT JOIN nodes n ON n.provider=t.provider AND n.external_id=t.external_id
                LEFT JOIN entity_nodes en ON en.node_id=n.id
                LEFT JOIN lang_anchor a ON a.entity_id=en.entity_id AND a.name=t.name"""
            anchor_cols = "a.language,a.votes"
        else:
            join = ""
            anchor_cols = "NULL,NULL"
        conn.execute("""CREATE TEMP TABLE lang_updates(
            provider TEXT,external_id TEXT,kind TEXT,name TEXT,normalized_name TEXT,dataset TEXT,
            source_field TEXT,language TEXT,rule TEXT)""")
        counts = Counter()

        def updates():
            for p, i, k, n, norm, d, f, il, iv, al, av in conn.execute(
                f"""SELECT t.provider,t.external_id,t.kind,t.name,t.normalized_name,t.dataset,t.source_field,
                    l.language,l.votes,{anchor_cols}
                    FROM title_names t LEFT JOIN lang_identity l USING(provider,external_id,name)
                    {join} WHERE t.language='und'"""
            ):
                if iv and iv != 1 or av and av != 1:
                    continue
                if (
                    d == "anime-and-manga/lists"
                    and f == "romaji"
                    and il in (None, "ja-Latn")
                    and al in (None, "ja-Latn")
                    and any(ch.isalpha() for ch in n)
                    and all(
                        not ch.isalpha() or unicodedata.name(ch, "").startswith("LATIN")
                        for ch in n
                    )
                ):
                    counts["field"] += 1
                    yield p, i, k, n, norm, d, f, "ja-Latn", "field"
                    continue
                script = script_language(n)
                language, rule = (
                    (il, "identity")
                    if iv == 1
                    else (al, "anchor")
                    if av == 1
                    else (script, "script")
                )
                if not language or language == "und":
                    continue
                if script != "und" and language.split("-")[0] != script:
                    continue
                counts[rule] += 1
                yield p, i, k, n, norm, d, f, language, rule

        conn.executemany(
            "INSERT INTO lang_updates VALUES(?,?,?,?,?,?,?,?,?)", updates()
        )
        conn.execute(
            """CREATE UNIQUE INDEX temp.lang_updates_key ON lang_updates(provider,external_id,kind,name,dataset,source_field)"""
        )
        before = conn.execute("SELECT COUNT(*) FROM title_names").fetchone()[0]
        conn.execute("""DELETE FROM title_names AS t WHERE t.language='und' AND EXISTS(
            SELECT 1 FROM lang_updates u WHERE (u.provider,u.external_id,u.kind,u.name,u.dataset,u.source_field)
            =(t.provider,t.external_id,t.kind,t.name,t.dataset,t.source_field))""")
        conn.execute(
            """INSERT INTO title_names
            SELECT provider,external_id,language,kind,name,normalized_name,dataset,source_field||?||rule
            FROM lang_updates""",
            (MARKER,),
        )
        if conn.execute("SELECT COUNT(*) FROM title_names").fetchone()[0] != before:
            raise RuntimeError("Language inference lost title claims")
        for table in (
            "lang_updates",
            "lang_identity",
            *(("lang_anchor",) if anchors else ()),
        ):
            conn.execute(f"DROP TABLE temp.{table}")
        conn.execute("""CREATE VIEW IF NOT EXISTS title_name_language_claims AS
            SELECT provider,external_id,language,kind,name,normalized_name,dataset,
            CASE WHEN instr(source_field,'|amdb-language:')>0 THEN substr(source_field,1,instr(source_field,'|amdb-language:')-1) ELSE source_field END AS source_field,
            CASE WHEN instr(source_field,'|amdb-language:')>0 THEN 'und' ELSE language END AS source_language,
            CASE WHEN instr(source_field,'|amdb-language:')>0 THEN substr(source_field,instr(source_field,'|amdb-language:')+length('|amdb-language:')) ELSE 'reported' END AS language_basis
            FROM title_names""")
        return dict(counts)
    except BaseException:
        conn.execute("ROLLBACK TO infer_title_languages")
        raise
    finally:
        conn.execute("RELEASE infer_title_languages")
