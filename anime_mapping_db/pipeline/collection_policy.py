"""One registry for sources which can reuse previous projected metadata."""


def uses_previous_snapshot(importer: str) -> bool:
    from anime_mapping_db.collectors.candidate_catalogues import NEW_IMPORTERS
    from anime_mapping_db.collectors.telegram_catalogues import TELEGRAM_IMPORTERS

    return importer in {
        *NEW_IMPORTERS,
        *TELEGRAM_IMPORTERS,
        "titles_anixart",
        "animeon",
        "titles_anisearch",
        "titles_anilist",
        "titles_tsukuyomi",
        "titles_onwave",
        "titles_animevost",
        "yummyani",
        "animelib",
        "titles_hikka",
        "titles_simkl",
        "titles_tmdb_movie",
        "titles_tmdb_tv",
    }
