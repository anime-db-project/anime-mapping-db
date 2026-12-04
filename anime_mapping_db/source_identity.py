"""Source-centric identifier projection over stable legacy graph keys.

Legacy keys are storage/routing identifiers, not public source namespaces.
No typed relationship is promoted to an AMDB equivalence edge.
"""

from __future__ import annotations

import sqlite3

# Only explicitly known representations are classified as slugs.
SLUG_KEYS = frozenset(
    {
        "tsukuyomi_slug",
        "animeone_slug",
        "animeyard_slug",
        "animezone",
        "frixysubs",
        "animexin",
        "anoboye",
        "donghuastream",
        "luciferdonghua",
        "animeav1",
        "latanime",
        "monoschinos",
        "voiranime",
        "an1me_slug",
        "franime_series",
        "animeon_slug",
        "animego_slug",
        "animevost_slug",
        "aniliberty_slug",
        "animethemes_slug",
        "hikka",
        "bsto_series",
        "kaize",
        "nautiljon",
        "yummyani",
        "letterboxd_slug",
    }
)
ALIAS_ONLY_KEYS = frozenset(
    {
        "tsukuyomi_slug",
        "animeone_slug",
        "animeyard_slug",
        "an1me_slug",
        "animeon_slug",
        "animego_slug",
        "animevost_slug",
        "aniliberty_slug",
        "animethemes_slug",
    }
)
SPECIAL_KINDS = {
    "tsukuyomi_observed_id": "observed_id",
    "franime_observed_id": "observed_id",
    "onwave_telegram_topic": "telegram_topic_id",
    "dublyazhnaya_telegram_title": "derived_title_key",
    "dublyazhnaya_telegram_message": "telegram_message_id",
    "franime_season": "season_key",
    "bsto_season": "season_key",
    "letterboxd_lid": "lid",
    "letterboxd_uid": "uid",
    "amazon_prime_video_asin": "asin",
}


def descriptor(key: str, source: str, scope: str) -> tuple[str, str, str]:
    if scope in {"slug", "title_slug"}:
        scope = "title"
    kind = "slug" if key in SLUG_KEYS else SPECIAL_KINDS.get(key, "id")
    return source, scope, kind


def _exists(conn: sqlite3.Connection, relation: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('table','view')",
            (relation,),
        ).fetchone()
        is not None
    )


def descriptors(conn: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    from anime_mapping_db.identifier_types import NAMESPACE_TYPES

    result = {
        key: descriptor(key, source, scope)
        for key, (source, scope, _) in NAMESPACE_TYPES.items()
    }
    if _exists(conn, "identifier_namespaces"):
        for key, source, scope in conn.execute(
            "SELECT namespace,source,identifier_type FROM identifier_namespaces"
        ):
            result.setdefault(key, descriptor(key, source, scope))
    return result


def _known(conn: sqlite3.Connection, key: str, value: str) -> bool:
    for relation, field in (("nodes", "provider"), ("title_catalogue_ids", "provider")):
        if (
            _exists(conn, relation)
            and conn.execute(
                f"SELECT 1 FROM {relation} WHERE {field}=? AND external_id=? LIMIT 1",
                (key, value),
            ).fetchone()
        ):
            if relation == "nodes" or key not in ALIAS_ONLY_KEYS:
                return True
    if key in ALIAS_ONLY_KEYS:
        return False
    return (
        _exists(conn, "identifier_aliases")
        and conn.execute(
            "SELECT 1 FROM identifier_aliases WHERE canonical_provider=? "
            "AND canonical_id=? LIMIT 1",
            (key, value),
        ).fetchone()
        is not None
    )


def resolve_typed(
    conn: sqlite3.Connection,
    namespace: str,
    value: str,
    *,
    entity_type: str | None = None,
    id_type: str | None = None,
) -> tuple[str, str] | None:
    """Return one legacy canonical key; fail closed on ambiguous typed claims."""
    from anime_mapping_db.identifier_types import canonical_alias

    candidates = set()
    for key, (source, scope, kind) in descriptors(conn).items():
        if source != namespace or (entity_type is not None and scope != entity_type):
            continue
        if id_type is not None and kind != id_type:
            continue
        alias = canonical_alias(conn, key, value)
        if alias is not None:
            candidates.add(alias)
            continue
        if (
            _exists(conn, "identifier_aliases")
            and conn.execute(
                "SELECT 1 FROM identifier_aliases WHERE namespace=? AND external_id=? LIMIT 1",
                (key, value),
            ).fetchone()
        ):
            # Includes reused historical slugs and shadowed canonical identifiers.
            return None
        if _known(conn, key, value):
            candidates.add((key, value))
    return next(iter(candidates)) if len(candidates) == 1 else None


def identifier_rows(
    conn: sqlite3.Connection, canonical: tuple[str, str]
) -> list[dict[str, str]]:
    """Only explicit aliases of this identity, not merely related entities."""
    types = descriptors(conn)
    key, value = canonical
    source, scope, kind = types.get(key, (key, "legacy_unverified", "id"))
    rows = [
        {
            "namespace": source,
            "entity_type": scope,
            "id_type": kind,
            "value": value,
            "status": "canonical",
        }
    ]
    if not _exists(conn, "identifier_aliases"):
        return rows
    for alias_key, alias_value, status, dataset in conn.execute(
        "SELECT namespace,external_id,status,dataset FROM identifier_aliases "
        "WHERE canonical_provider=? AND canonical_id=? ORDER BY namespace,external_id",
        canonical,
    ):
        alias_source, alias_scope, alias_kind = types.get(
            alias_key, (alias_key, "legacy_unverified", "id")
        )
        rows.append(
            {
                "namespace": alias_source,
                "entity_type": alias_scope,
                "id_type": alias_kind,
                "value": alias_value,
                "status": status,
                "dataset": dataset,
            }
        )
    return rows


def create_source_views(conn: sqlite3.Connection) -> None:
    """Normalize source metadata after physical graph compaction.

    The old namespace relation is reconstructed as a compatibility view.
    Core profiles expose aliases but not a partial catalogue inventory.
    """
    legacy = conn.execute(
        "SELECT type FROM sqlite_master WHERE name='identifier_namespaces'"
    ).fetchone()
    if legacy and legacy[0] == "table":
        conn.execute("""
            CREATE TABLE source_namespaces (
                namespace TEXT PRIMARY KEY
            ) WITHOUT ROWID
        """)
        conn.execute("""
            CREATE TABLE source_identifier_keys (
                legacy_namespace TEXT PRIMARY KEY,
                namespace TEXT NOT NULL REFERENCES source_namespaces(namespace),
                entity_type TEXT NOT NULL,
                id_type TEXT NOT NULL,
                cardinality TEXT NOT NULL CHECK(cardinality IN ('one','many')),
                legacy_identifier_type TEXT NOT NULL
            ) WITHOUT ROWID
        """)
        conn.execute("""
            INSERT INTO source_namespaces
            SELECT DISTINCT source FROM identifier_namespaces
        """)
        conn.executemany(
            "INSERT INTO source_identifier_keys VALUES (?,?,?,?,?,?)",
            (
                (key, *descriptor(key, source, scope), cardinality, scope)
                for key, source, scope, cardinality in conn.execute(
                    "SELECT namespace,source,identifier_type,cardinality "
                    "FROM identifier_namespaces"
                )
            ),
        )
        conn.execute("DROP TABLE identifier_namespaces")
    if not _exists(conn, "source_identifier_keys"):
        return
    conn.execute("""
        CREATE VIEW IF NOT EXISTS identifier_namespaces AS
        SELECT legacy_namespace AS namespace, namespace AS source,
            legacy_identifier_type AS identifier_type, cardinality
        FROM source_identifier_keys
    """)
    conn.execute("""
        CREATE VIEW IF NOT EXISTS source_identifier_types AS
        SELECT namespace,legacy_namespace,entity_type,id_type,cardinality
        FROM source_identifier_keys
    """)
    if _exists(conn, "identifier_aliases"):
        conn.execute("""
            CREATE VIEW IF NOT EXISTS typed_identifier_aliases AS
            SELECT a.namespace, a.entity_type, a.id_type, x.external_id AS value,
                c.namespace AS canonical_namespace,
                c.entity_type AS canonical_entity_type,
                c.id_type AS canonical_id_type, x.canonical_id,
                x.status, x.dataset
            FROM identifier_aliases x
            JOIN source_identifier_types a ON a.legacy_namespace=x.namespace
            JOIN source_identifier_types c ON c.legacy_namespace=x.canonical_provider
        """)
    if _exists(conn, "source_references"):
        conn.execute("""
            CREATE VIEW IF NOT EXISTS typed_source_references AS
            SELECT a.namespace AS source_namespace, a.entity_type AS source_entity_type,
                a.id_type AS source_id_type, r.source_id,
                b.namespace AS target_namespace, b.entity_type AS target_entity_type,
                b.id_type AS target_id_type, r.target_id, r.relation_scope
            FROM source_references r
            JOIN source_identifier_types a ON a.legacy_namespace=r.source_provider
            JOIN source_identifier_types b ON b.legacy_namespace=r.target_provider
        """)
    if _exists(conn, "identifier_labels"):
        conn.execute("""
            CREATE VIEW IF NOT EXISTS typed_identifier_labels AS
            SELECT t.namespace,t.entity_type,t.id_type,l.external_id AS value,
                l.label,l.dataset
            FROM identifier_labels l
            JOIN source_identifier_types t ON t.legacy_namespace=l.namespace
        """)
    if _exists(conn, "title_catalogue_ids") and _exists(conn, "nodes"):
        conn.execute("""
            CREATE VIEW IF NOT EXISTS typed_identifier_registry AS
            SELECT DISTINCT t.namespace,t.entity_type,t.id_type,i.external_id AS value
            FROM (
                SELECT provider,external_id FROM title_catalogue_ids
                UNION ALL SELECT provider,external_id FROM nodes
            ) i JOIN source_identifier_types t ON t.legacy_namespace=i.provider
        """)
