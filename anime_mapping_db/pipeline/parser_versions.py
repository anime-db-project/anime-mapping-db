"""Explicit snapshot projection revisions, independent of application version."""

# Bump only when collection/projection semantics change, not on unrelated
# commits. The scheduler retries changed parsers once within access policy.
# Raw input snapshots can be re-imported locally by the offline release build.
_REVISIONS = {
    "allanime": 2,
    "tioanime": 3,
    "titles_onwave": 2,
    "titles_animevost": 2,
    "titles_anilist": 4,
    "titles_shikimori": 2,
    "titles_anisearch": 2,
    "titles_tsukuyomi": 2,
    "titles_voiranime": 2,
    "titles_simkl": 3,
    "titles_tmdb_movie": 2,
    "titles_tmdb_tv": 2,
    "titles_hikka": 2,
    "titles_animezone": 2,
    "titles_anizone": 2,
    "titles_latanime": 2,
    "titles_anixart": 2,
}


def parser_revision(importer: str) -> int:
    return _REVISIONS.get(importer, 1)
