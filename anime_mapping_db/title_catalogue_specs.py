"""Fixed title catalogue endpoints shared by configuration and collectors."""

CATALOGUES = {
    "titles_wikidata": (
        "wikidata", "https://www.wikidata.org/w/api.php", "paginated"
    ),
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
