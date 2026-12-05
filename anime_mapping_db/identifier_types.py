"""Typed identifier aliases and relationship lookups outside the identity graph."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

# Unknown legacy namespaces are intentionally not assigned a guessed title scope.
NAMESPACE_TYPES = {
    "anixart": ("anixart", "title", "one"),
    "franime_observed_id": ("franime", "unverified_title_scope", "many"),
    "animeone_slug": ("animeone", "slug", "many"),
    "animeyard_slug": ("animeyard", "slug", "many"),
    "onwave_telegram_topic": ("onwave", "title", "many"),
    "dublyazhnaya_telegram_title": ("dublyazhnaya", "unverified_title_scope", "many"),
    "dublyazhnaya_telegram_message": ("dublyazhnaya", "episode", "many"),
    "animeone": ("animeone", "title", "one"),
    "animezone": ("animezone", "title", "one"),
    "frixysubs": ("frixysubs", "title", "one"),
    "animexin": ("animexin", "title", "one"),
    "anoboye": ("anoboye", "title", "one"),
    "donghuastream": ("donghuastream", "title", "one"),
    "luciferdonghua": ("luciferdonghua", "title", "one"),
    "animeav1": ("animeav1", "title", "one"),
    "latanime": ("latanime", "unverified_title_scope", "many"),
    "monoschinos": ("monoschinos", "title", "one"),
    "voiranime": ("voiranime", "title", "one"),
    "an1me": ("an1me", "title", "one"),
    "anizone": ("anizone", "title", "one"),
    "tsukuyomi": ("tsukuyomi", "title", "one"),
    "tsukuyomi_slug": ("tsukuyomi", "slug", "many"),
    "tsukuyomi_observed_id": ("tsukuyomi", "unverified_title_scope", "many"),
    "proxer": ("proxer", "title", "one"),
    "animeyard": ("animeyard", "title", "one"),
    "an1me_slug": ("an1me", "slug", "many"),
    "franime_series": ("franime", "series", "many"),
    "franime_season": ("franime", "season", "many"),
    "onwave": ("onwave", "title", "one"),
    "kaize": ("kaize", "title", "one"),
    "kaize_id": ("kaize", "title", "one"),
    "nautiljon": ("nautiljon", "title", "one"),
    "nautiljon_id": ("nautiljon", "title", "one"),
    "yummyani": ("yummyani", "unverified_title_scope", "one"),
    "yummyani_id": ("yummyani", "unverified_title_scope", "one"),
    "letterboxd_lid": ("letterboxd", "unverified_title_scope", "one"),
    "letterboxd_uid": ("letterboxd", "unverified_title_scope", "one"),
    "letterboxd_slug": ("letterboxd", "unverified_title_scope", "one"),
    "netflix": ("netflix", "series_or_title", "many"),
    "netflix_season": ("netflix", "season", "many"),
    "hulu_movie": ("hulu", "movie", "one"),
    "hulu_series": ("hulu", "series", "many"),
    "disneyplus_movie": ("disneyplus", "movie", "one"),
    "disneyplus_series": ("disneyplus", "series", "many"),
    "amazon_prime_video_asin": ("primevideo", "unverified_title_scope", "many"),
    "primevideo_title": ("primevideo", "unverified_title_scope", "many"),
    "animevost": ("animevost", "title", "one"),
    "animevost_slug": ("animevost", "slug", "many"),
    "bsto_series": ("bsto", "series", "many"),
    "bsto_season": ("bsto", "season", "many"),
    "animego": ("animego", "title", "one"),
    "animego_slug": ("animego", "slug", "many"),
    "animeon": ("animeon", "title", "one"),
    "hikka": ("hikka", "title_slug", "one"),
    "bangumi": ("bangumi", "title", "one"),
    "bangumi_episode": ("bangumi", "episode", "many"),
    "aniliberty_episode": ("aniliberty", "episode", "many"),
    "aniliberty_franchise": ("aniliberty", "franchise", "many"),
    "aniliberty_franchise_membership": ("aniliberty", "franchise_membership", "many"),
    "animethemes": ("animethemes", "title", "one"),
    "animethemes_slug": ("animethemes", "slug", "many"),
    "simkl": ("simkl", "title", "one"),
    "aniliberty": ("aniliberty", "title", "one"),
    "aniliberty_slug": ("aniliberty", "slug", "many"),
    "kodik_material": ("kodik", "material", "many"),
    "animeon_slug": ("animeon", "slug", "many"),
    "animeon_franchise": ("animeon", "franchise", "many"),
    "allanime": ("allanime", "title", "one"),
    "kodik": ("kodik", "material", "many"),
    "kodik_translation": ("kodik", "translation", "many"),
    "imdb": ("imdb", "series_or_title", "many"),
    "kinopoisk": ("kinopoisk", "series_or_title", "many"),
    "mal": ("mal", "title", "one"),
    "anilist": ("anilist", "title", "one"),
    "shikimori": ("shikimori", "title", "one"),
    "kitsu": ("kitsu", "title", "one"),
    "crunchyroll": ("crunchyroll", "legacy_unverified", "one"),
    "crunchyroll_series": ("crunchyroll", "series", "many"),
    "crunchyroll_season": ("crunchyroll", "season", "many"),
    "tmdb_movie": ("tmdb", "movie", "one"),
    "tmdb_tv": ("tmdb", "series", "many"),
    "tvdb_movie": ("tvdb", "movie", "one"),
    "tvdb": ("tvdb", "series_or_title", "many"),
    "tmdb": ("tmdb", "unverified_title_scope", "many"),
    "worldart": ("worldart", "unverified_title_scope", "many"),
    "anidub": ("anidub", "title", "one"),
    "tvdb_season": ("tvdb", "season", "many"),
    "alloha": ("alloha", "unverified_title_scope", "many"),
}

TABLES = (
    "identifier_namespaces",
    "identifier_aliases",
    "identifier_labels",
    "source_references",
)


def create_identifier_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS identifier_namespaces (
            namespace TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            identifier_type TEXT NOT NULL,
            cardinality TEXT NOT NULL CHECK(cardinality IN ('one', 'many'))
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS identifier_aliases (
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            canonical_provider TEXT NOT NULL,
            canonical_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('current', 'historical')),
            dataset TEXT NOT NULL,
            PRIMARY KEY(namespace, external_id, canonical_provider, canonical_id)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS identifier_aliases_canonical
            ON identifier_aliases(canonical_provider, canonical_id, namespace, external_id);
        CREATE TABLE IF NOT EXISTS identifier_labels (
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            label TEXT NOT NULL,
            dataset TEXT NOT NULL,
            PRIMARY KEY(namespace, external_id, label, dataset)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS source_references (
            source_provider TEXT NOT NULL,
            source_id TEXT NOT NULL,
            target_provider TEXT NOT NULL,
            target_id TEXT NOT NULL,
            relation_scope TEXT NOT NULL,
            PRIMARY KEY(source_provider, source_id, target_provider, target_id)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS source_references_reverse
            ON source_references(target_provider, target_id, source_provider, source_id);
    """)
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name='nodes'"
    ).fetchone():
        conn.execute("""
            INSERT OR IGNORE INTO identifier_namespaces
            SELECT DISTINCT provider, provider, 'legacy_unverified', 'one' FROM nodes
        """)
    conn.executemany(
        "INSERT OR REPLACE INTO identifier_namespaces VALUES (?, ?, ?, ?)",
        ((key, *value) for key, value in NAMESPACE_TYPES.items()),
    )
    conn.commit()


def canonical_alias(
    conn: sqlite3.Connection, namespace: str, external_id: str
) -> tuple[str, str] | None:
    """Resolve only a uniquely claimed alias; reuse makes historical aliases ambiguous."""
    if namespace == "kodik_material":
        try:
            if conn.execute(
                "SELECT 1 FROM kodik_material_ids WHERE material_id=?", (external_id,)
            ).fetchone():
                return "kodik", external_id
        except sqlite3.OperationalError:
            pass
    try:
        rows = conn.execute(
            "SELECT canonical_provider, canonical_id FROM identifier_aliases "
            "WHERE namespace=? AND external_id=?",
            (namespace, external_id),
        ).fetchall()
    except sqlite3.OperationalError:
        return None
    if len(rows) != 1:
        return None
    provider, native = rows[0]
    # An alias must not shadow a current canonical identity.
    if namespace == provider and external_id != native:
        if (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name='nodes'"
            ).fetchone()
            and conn.execute(
                "SELECT 1 FROM nodes WHERE provider=? AND external_id=?",
                (namespace, external_id),
            ).fetchone()
        ):
            return None
    if namespace == provider and external_id != native:
        if conn.execute(
            "SELECT 1 FROM identifier_aliases WHERE canonical_provider=? "
            "AND canonical_id=? AND status='current' LIMIT 1",
            (namespace, external_id),
        ).fetchone():
            return None
    return str(provider), str(native)


@dataclass(frozen=True, slots=True)
class TypedReference:
    namespace: str
    external_id: str
    relation_scope: str
    direction: str


class IdentifierResolver:
    """Lookup multi-valued scoped relationships without asserting equivalence."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def canonical(
        self,
        namespace: str,
        external_id: str,
        *,
        entity_type: str | None = None,
        id_type: str | None = None,
    ) -> tuple[str, str] | None:
        from anime_mapping_db.source_identity import descriptors, resolve_typed

        if not self.path.is_file():
            return None
        with closing(self._connect()) as conn:
            types = descriptors(conn)
            if (
                entity_type is not None
                or id_type is not None
                or any(source == namespace for source, _, _ in types.values())
            ):
                return resolve_typed(
                    conn,
                    namespace,
                    external_id,
                    entity_type=entity_type,
                    id_type=id_type,
                )
            return canonical_alias(conn, namespace, external_id)

    def identifiers(
        self,
        namespace: str,
        external_id: str,
        *,
        entity_type: str | None = None,
        id_type: str | None = None,
    ) -> list[dict[str, str]]:
        from anime_mapping_db.source_identity import identifier_rows

        canonical = self.canonical(
            namespace, external_id, entity_type=entity_type, id_type=id_type
        )
        if canonical is None:
            return []
        with closing(self._connect()) as conn:
            return identifier_rows(conn, canonical)

    def aliases(self, namespace: str, external_id: str) -> list[dict]:
        if not self.path.is_file():
            return []
        with closing(self._connect()) as conn:
            try:
                rows = conn.execute(
                    "SELECT namespace, external_id, status, dataset FROM identifier_aliases "
                    "WHERE canonical_provider=? AND canonical_id=? "
                    "ORDER BY namespace, status, external_id",
                    (namespace, external_id),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [
            {"namespace": ns, "id": value, "status": status, "dataset": dataset}
            for ns, value, status, dataset in rows
        ]

    def related(self, namespace: str, external_id: str) -> list[TypedReference]:
        if not self.path.is_file():
            return []
        with closing(self._connect()) as conn:
            canonical = canonical_alias(conn, namespace, external_id)
            if canonical is not None:
                namespace, external_id = canonical
            try:
                rows = conn.execute(
                    """
                    SELECT target_provider, target_id, relation_scope, 'outgoing'
                    FROM source_references WHERE source_provider=? AND source_id=?
                    UNION ALL
                    SELECT source_provider, source_id, relation_scope, 'incoming'
                    FROM source_references WHERE target_provider=? AND target_id=?
                    ORDER BY 1, 2, 3, 4
                    """,
                    (namespace, external_id, namespace, external_id),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [TypedReference(*row) for row in rows]

    def labels(self, namespace: str, external_id: str) -> list[str]:
        if not self.path.is_file():
            return []
        with closing(self._connect()) as conn:
            try:
                rows = conn.execute(
                    "SELECT DISTINCT label FROM identifier_labels "
                    "WHERE namespace=? AND external_id=? ORDER BY label",
                    (namespace, external_id),
                )
                return [str(row[0]) for row in rows]
            except sqlite3.OperationalError:
                return []
