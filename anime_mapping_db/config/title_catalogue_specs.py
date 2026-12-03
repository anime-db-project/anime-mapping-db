"""Fixed title catalogue endpoints shared by configuration and collectors."""

CATALOGUES = {
    "titles_onwave": ("onwave", "https://onwavedub.org/api/v1/catalog", "paginated"),
    "titles_animevost": ("animevost", "https://animevost.org/sitemap.xml", "paginated"),
    "titles_bsto": ("bsto_series", "https://bs.to/andere-serien", "paginated"),
    "titles_soruly_chinese": (
        "anilist",
        "https://raw.githubusercontent.com/soruly/anilist-chinese/master/anilist-chinese.json",
        "single",
    ),
    "titles_animego": ("animego", "https://animego.me/anime", "paginated"),
    "titles_bangumi": (
        "bangumi",
        "https://raw.githubusercontent.com/bangumi/Archive/master/aux/latest.json",
        "single",
    ),
    "titles_animethemes": (
        "animethemes",
        "https://api.animethemes.moe/anime/",
        "paginated",
    ),
    "titles_hikka": ("hikka", "https://api.hikka.io/anime", "paginated"),
    "titles_simkl": ("simkl", "https://api.simkl.com/anime", "paginated"),
    "titles_tmdb_movie": (
        "tmdb_movie",
        "https://api.themoviedb.org/3/movie",
        "paginated",
    ),
    "titles_tmdb_tv": (
        "tmdb_tv",
        "https://api.themoviedb.org/3/tv",
        "paginated",
    ),
    "titles_wikidata": ("wikidata", "https://www.wikidata.org/w/api.php", "paginated"),
    "titles_mal": ("mal", "https://api.myanimelist.net/v2/anime/ranking", "paginated"),
    "titles_shikimori": ("shikimori", "https://shikimori.io/api/graphql", "paginated"),
    "titles_anilist": ("anilist", "https://graphql.anilist.co", "paginated"),
    "titles_kitsu": ("kitsu", "https://kitsu.io/api/edge/anime", "paginated"),
    "titles_anisearch": (
        "anisearch",
        "https://api.anisearch.com/v1/anime",
        "paginated",
    ),
    "titles_anidb": ("anidb", "https://anidb.net/api/anime-titles.xml.gz", "single"),
    "titles_imdb": (
        "imdb",
        "https://datasets.imdbws.com/title.basics.tsv.gz",
        "single",
    ),
}
