"""Fixed title catalogue endpoints shared by configuration and collectors."""

CATALOGUES = {
    "titles_anixart": ("anixart", "https://anixart-app.com", "paginated"),
    "titles_aniliberty_franchises": (
        "aniliberty_franchise",
        "https://api.anilibria.app/api/v1/anime/franchises",
        "paginated",
    ),
    "titles_dublyazhnaya": (
        "kinopoisk",
        "https://dublyajnaya.studio/projects.json",
        "single",
    ),
    "titles_onwave_telegram": (
        "onwave_telegram_topic",
        "https://telegram.org",
        "paginated",
    ),
    "titles_dublyazhnaya_telegram": (
        "dublyazhnaya_telegram_title",
        "https://telegram.org",
        "paginated",
    ),
    "titles_animeone": ("animeone", "https://animeone.click/sitemap.xml", "paginated"),
    "titles_an1me": ("an1me", "https://an1me.to/wp-json/wp/v2/anime", "paginated"),
    "titles_animezone": ("animezone", "https://animezone.pl/sitemap.xml", "paginated"),
    "titles_frixysubs": (
        "frixysubs",
        "https://frixysubs.pl/FrixySubsAnime-sitemap.xml.gz",
        "paginated",
    ),
    "titles_animexin": (
        "animexin",
        "https://animexin.dev/sitemap_index.xml",
        "paginated",
    ),
    "titles_anoboye": ("anoboye", "https://anoboye.com/sitemap.xml", "paginated"),
    "titles_donghuastream": (
        "donghuastream",
        "https://donghuastream.org/sitemap_index.xml",
        "paginated",
    ),
    "titles_luciferdonghua": (
        "luciferdonghua",
        "https://luciferdonghua.in/sitemap_index.xml",
        "paginated",
    ),
    "titles_franime": (
        "franime_season",
        "https://franime.fr/sitemap_animes.txt",
        "paginated",
    ),
    "titles_animeav1": ("animeav1", "https://animeav1.com/catalogo", "paginated"),
    "titles_anizone": ("anizone", "https://anizone.to/anime", "paginated"),
    "titles_tsukuyomi": (
        "tsukuyomi",
        "https://tsukuyomi.tv/api/library/media/browse",
        "paginated",
    ),
    "titles_latanime": ("latanime", "https://latanime.org/animes", "paginated"),
    "titles_monoschinos": (
        "monoschinos",
        "https://monoschinos.st/sitemap.xml",
        "paginated",
    ),
    "titles_voiranime": (
        "voiranime",
        "https://voiranime.cx/liste-danimes/",
        "paginated",
    ),
    "titles_proxer": (
        "proxer",
        "https://proxer.me/api/v1/list/entrysearch",
        "paginated",
    ),
    "titles_animeyard": (
        "animeyard",
        "https://animeyard.org/news_pages.xml",
        "paginated",
    ),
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
