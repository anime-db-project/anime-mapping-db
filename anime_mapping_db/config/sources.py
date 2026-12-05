"""Source catalogue declarations and authorization preflight."""

from __future__ import annotations

import os
from urllib.parse import quote, urlsplit

from anime_mapping_db.config.settings import MappingSourceSpec, _env_bool, _env_float

_WIKIDATA_BAHAMUT_QUERY = """
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
SELECT ?item ?bahamut ?mal ?anilist ?anidb WHERE {
  ?item wdt:P13424 ?bahamut .
  OPTIONAL { ?item wdt:P4086 ?mal . }
  OPTIONAL { ?item wdt:P8729 ?anilist . }
  OPTIONAL { ?item wdt:P5646 ?anidb . }
  FILTER(BOUND(?mal) || BOUND(?anilist) || BOUND(?anidb))
}
ORDER BY ?item ?bahamut ?mal ?anilist ?anidb
""".strip()

_WIKIDATA_MULTI_LEGACY_QUERY = """
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
SELECT DISTINCT ?item ?prop ?id WHERE {
  VALUES ?anchorProp {
    wdt:P4086 wdt:P8729 wdt:P5646 wdt:P11495 wdt:P12477
    wdt:P1985 wdt:P11349 wdt:P12489 wdt:P12427
  }
  ?item ?anchorProp ?anchorId .
  VALUES ?prop {
    wdt:P4086 wdt:P8729 wdt:P5646 wdt:P11495 wdt:P12477
    wdt:P1985 wdt:P11349 wdt:P12489 wdt:P12427 wdt:P13424
    wdt:P5732 wdt:P5733 wdt:P11330 wdt:P5845 wdt:P12005
    wdt:P7017 wdt:P9573 wdt:P11039 wdt:P7886 wdt:P11551 wdt:P11176
    wdt:P1874 wdt:P6466 wdt:P6467 wdt:P7595 wdt:P7596
    wdt:P8055 wdt:P14440
  }
  ?item ?prop ?id .
}
ORDER BY ?item ?prop ?id
LIMIT 500000
""".strip()

_WIKIDATA_MULTI_QUERY = """
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX wikibase: <http://wikiba.se/ontology#>
SELECT DISTINCT ?item ?prop ?id ?formatter WHERE {
  VALUES ?anchorProp {
    wdt:P4086 wdt:P8729 wdt:P5646 wdt:P11495 wdt:P12477
    wdt:P1985 wdt:P11349 wdt:P12489 wdt:P12427
  }
  ?item ?anchorProp ?anchorId .
  VALUES ?prop {
    wdt:P4086 wdt:P8729 wdt:P5646 wdt:P11495 wdt:P12477
    wdt:P1985 wdt:P11349 wdt:P12489 wdt:P12427 wdt:P13424
    wdt:P5732 wdt:P5733 wdt:P11330 wdt:P5845 wdt:P12005
    wdt:P7017 wdt:P9573 wdt:P11039 wdt:P7886 wdt:P11551 wdt:P11176
    wdt:P1874 wdt:P6466 wdt:P6467 wdt:P7595 wdt:P7596
    wdt:P8055 wdt:P14440
    wdt:P345 wdt:P4947 wdt:P4983 wdt:P2603 wdt:P4835 wdt:P12196 wdt:P6127
  }
  ?item ?prop ?id .
  OPTIONAL { ?property wikibase:directClaim ?prop ; wdt:P1630 ?formatter . }
}
ORDER BY ?item ?prop ?id ?formatter
LIMIT 500000
""".strip()


def _sparql_url(endpoint: str, query: str) -> str:
    return endpoint.rstrip("?") + "?format=json&query=" + quote(query, safe="")


_WIKIDATA_QLEVER = "https://qlever.dev/api/wikidata"
_WIKIDATA_WDQS = "https://query.wikidata.org/sparql"
_WIKIDATA_BAHAMUT_URL = _sparql_url(_WIKIDATA_QLEVER, _WIKIDATA_BAHAMUT_QUERY)
_WIKIDATA_BAHAMUT_FALLBACK = _sparql_url(_WIKIDATA_WDQS, _WIKIDATA_BAHAMUT_QUERY)
_WIKIDATA_MULTI_LEGACY_URL = _sparql_url(_WIKIDATA_QLEVER, _WIKIDATA_MULTI_LEGACY_QUERY)
_WIKIDATA_MULTI_URL = _sparql_url(_WIKIDATA_QLEVER, _WIKIDATA_MULTI_QUERY)
_WIKIDATA_MULTI_FALLBACK = _sparql_url(_WIKIDATA_WDQS, _WIKIDATA_MULTI_QUERY)

SOURCE_SPECS: tuple[MappingSourceSpec, ...] = (
    MappingSourceSpec(
        name="Fribb/anime-lists",
        url="https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-full.json",
        importer="fribb",
        required=True,
        license_note="No explicit repository dataset license; runtime download only.",
    ),
    MappingSourceSpec(
        name="Kometa-Team/Anime-IDs",
        url="https://raw.githubusercontent.com/Kometa-Team/Anime-IDs/master/anime_ids.json",
        importer="kometa",
        required=True,
        license_note="Repository MIT; generated data contains upstream mappings.",
    ),
    MappingSourceSpec(
        name="Anime-Lists/anime-lists",
        url="https://raw.githubusercontent.com/Anime-Lists/anime-lists/master/anime-list-full.xml",
        importer="anime_lists",
        required=True,
        license_note="No explicit repository dataset license; runtime download only.",
    ),
    MappingSourceSpec(
        name="cplieger/animap",
        url="https://github.com/cplieger/animap/releases/latest/download/animap.json",
        importer="animap",
        required=True,
        license_note="ODbL-1.0 + DbCL-1.0 data; Apache-2.0 code.",
        checksum_url="https://github.com/cplieger/animap/releases/latest/download/animap.json.sha256",
    ),
    MappingSourceSpec(
        name="cedya77/anime-offline-database",
        url="https://github.com/cedya77/anime-offline-database/releases/latest/download/anime-offline-database.jsonl",
        importer="manami",
        required=False,
        license_note="ODbL-1.0 + DbCL-1.0; maintained fork of manami-project/anime-offline-database.",
    ),
    MappingSourceSpec(
        name="anibridge/anibridge-mappings",
        url="https://github.com/anibridge/anibridge-mappings/releases/download/v3/mappings.min.json",
        importer="anibridge",
        required=False,
        license_note="MIT repository; generated mapping data inherits upstream obligations.",
    ),
    MappingSourceSpec(
        name="Wikidata/Bahamut Animation Crazy",
        url=_WIKIDATA_BAHAMUT_URL,
        importer="wikidata_bahamut",
        required=False,
        license_note="Wikidata structured data is CC0 1.0.",
        check_interval="wikidata",
        fallback_urls=(_WIKIDATA_BAHAMUT_FALLBACK,),
    ),
    MappingSourceSpec(
        name="rensetsu/db.notify.rensetsu-mirai",
        url="https://raw.githubusercontent.com/rensetsu/db.notify.rensetsu-mirai/main/notify_min.json",
        importer="notify_rensetsu",
        required=False,
        license_note="MIT repository; Notify-derived mapping data is consumed from the GitHub dump only.",
    ),
    MappingSourceSpec(
        name="kawaiioverflow/arm",
        url="https://raw.githubusercontent.com/kawaiioverflow/arm/master/arm.json",
        importer="arm",
        required=False,
        license_note="MIT package metadata; public GitHub JSON mapping dump.",
    ),
    MappingSourceSpec(
        name="rensetsu/db.trakt.extended-anitrakt TV",
        url="https://raw.githubusercontent.com/rensetsu/db.trakt.extended-anitrakt/main/json/output/tv_ex.json",
        importer="anitrakt_tv",
        required=False,
        license_note="MIT repository; public GitHub JSON mapping dump.",
    ),
    MappingSourceSpec(
        name="rensetsu/db.trakt.extended-anitrakt Movies",
        url="https://raw.githubusercontent.com/rensetsu/db.trakt.extended-anitrakt/main/json/output/movies_ex.json",
        importer="anitrakt_movie",
        required=False,
        license_note="MIT repository; public GitHub JSON mapping dump.",
    ),
    MappingSourceSpec(
        name="rensetsu/db.rensetsu.public-dump SilverYasha",
        url="https://raw.githubusercontent.com/rensetsu/db.rensetsu.public-dump/main/Silveryasha/silveryasha_raw.json",
        importer="silveryasha",
        required=False,
        license_note="CC0-1.0 public GitHub dump.",
    ),
    MappingSourceSpec(
        name="rensetsu/db.rensetsu.public-dump AnimeThemes",
        url="https://raw.githubusercontent.com/rensetsu/db.rensetsu.public-dump/main/AnimeThemes/animethemes_min.json",
        importer="animethemes",
        required=False,
        license_note="CC0-1.0 public GitHub dump; converted AnimeThemes mappings, consumed as anchor-validated supplemental enrichment.",
        supplemental=True,
    ),
    MappingSourceSpec(
        name="anime-and-manga/lists",
        url="https://raw.githubusercontent.com/anime-and-manga/lists/main/anime-full.json",
        importer="anime_and_manga_lists",
        required=False,
        license_note="Public GitHub mapping dump; repository has no explicit dataset license.",
    ),
    MappingSourceSpec(
        name="shinkro/community-mapping",
        url="https://raw.githubusercontent.com/shinkro/community-mapping/main/shinkrodb/malid-anidbid-tvdbid-tmdbid.json",
        importer="shinkro",
        required=False,
        license_note="MIT repository; corroborating title-level MAL/TVDB/TMDB mappings only, season and episode fields are excluded.",
    ),
    MappingSourceSpec(
        name="notseteve/AnimeAggregations",
        url="https://raw.githubusercontent.com/notseteve/AnimeAggregations/main/aggregate/AnimeToExternal.json",
        importer="animeaggregations",
        required=False,
        license_note="Unlicense repository; aggregate external IDs are consumed only as anchor-validated supplemental enrichment.",
        supplemental=True,
    ),
    MappingSourceSpec(
        name="Wikidata multi-ID",
        url=_WIKIDATA_MULTI_URL,
        importer="wikidata_multi",
        required=False,
        license_note="Wikidata structured data is CC0 1.0; QLever is the primary bulk query backend with WDQS fallback.",
        check_interval="wikidata",
        supplemental=True,
        fallback_urls=(_WIKIDATA_MULTI_FALLBACK,),
    ),
    MappingSourceSpec(
        name="nattadasu/animeApi",
        url="https://raw.githubusercontent.com/nattadasu/animeApi/v3/database/animeapi.tsv",
        importer="animeapi",
        required=False,
        license_note="Compiled database: ODbL-1.0 + DbCL-1.0; consumed as a GitHub-hosted TSV, never via the AnimeAPI HTTP service.",
        supplemental=True,
    ),
)

# Only factual identifiers are imported, not upstream metadata or artwork.
# MIT-0 covers upstream code; aggregated data retains its original terms.
MEDIA_INDEX_SOURCE = MappingSourceSpec(
    name="anilifecommunity/media-index",
    url="https://raw.githubusercontent.com/anilifecommunity/media-index/main/data/id-map.json",
    importer="media_index",
    required=False,
    license_note="MIT-0 code only; aggregated identifiers retain upstream data terms; redistribution rights not independently confirmed.",
    supplemental=True,
)
if _env_bool("MAPPINGS_ENABLE_MEDIA_INDEX", False):
    SOURCE_SPECS += (MEDIA_INDEX_SOURCE,)

ANILIBERTY_SOURCE = MappingSourceSpec(
    name="AniLiberty catalog",
    url="https://api.anilibria.app/api/v1/anime/catalog/releases",
    importer="aniliberty",
    collection_mode="paginated",
    required=False,
    license_note="Public AniLiberty API v1; only explicit title ID cross-references; upstream data terms apply.",
    supplemental=True,
)
if _env_bool("MAPPINGS_ENABLE_ANILIBERTY", True):
    SOURCE_SPECS += (ANILIBERTY_SOURCE,)

SOVETROMANTICA_SOURCE = MappingSourceSpec(
    name="notwindstone/MALToAnything SovetRomantica",
    url="https://raw.githubusercontent.com/notwindstone/MALToAnything/main/sovetromantica/sovetromantica-mapped.json",
    importer="sovetromantica",
    required=False,
    license_note="GPL-3.0 repository; historical API-derived Shikimori cross-references, upstream data terms apply.",
    supplemental=True,
)
if _env_bool("MAPPINGS_ENABLE_SOVETROMANTICA", True):
    SOURCE_SPECS += (SOVETROMANTICA_SOURCE,)

# Explicit season-to-MAL overrides only, not the discontinued mapping backup.
MALSYNC_CRUNCHYROLL_SOURCE = MappingSourceSpec(
    name="MALSync Crunchyroll season overrides",
    url="https://raw.githubusercontent.com/MALSync/MALSync/master/src/pages-chibi/implementations/Crunchyroll/catalog.json",
    importer="malsync_crunchyroll",
    required=False,
    license_note="GPL-3.0-only repository; explicit zero-offset MAL season overrides only; upstream data terms apply.",
    supplemental=True,
)
MALSYNC_NETFLIX_SOURCE = MappingSourceSpec(
    name="MALSync Netflix season overrides",
    url="https://raw.githubusercontent.com/MALSync/MALSync/master/src/pages-chibi/implementations/Netflix/overrides.json",
    importer="malsync_netflix",
    required=False,
    license_note="GPL-3.0-only repository; explicit zero-offset MAL season overrides only; upstream data terms apply.",
    supplemental=True,
)
if _env_bool("MAPPINGS_ENABLE_MALSYNC_CRUNCHYROLL", True):
    SOURCE_SPECS += (MALSYNC_CRUNCHYROLL_SOURCE,)
if _env_bool("MAPPINGS_ENABLE_MALSYNC_NETFLIX", True):
    SOURCE_SPECS += (MALSYNC_NETFLIX_SOURCE,)

# Native catalogue discovered while auditing MALSync's Anime365 adapter.
ANIME365_SOURCE = MappingSourceSpec(
    name="Anime365 catalog",
    url="https://smotret-anime.app/api/series",
    importer="anime365",
    collection_interval_hours=_env_float(
        "MAPPINGS_ANIME365_INTERVAL_HOURS", 48.0, 24.0
    ),
    collection_mode="paginated",
    required=False,
    license_note="Public metadata API; explicit numeric series and MyAnimeList IDs only; upstream redistribution terms apply.",
    supplemental=True,
)
if _env_bool("MAPPINGS_ENABLE_ANIME365", True):
    SOURCE_SPECS += (ANIME365_SOURCE,)

DOCCHI_SOURCE = MappingSourceSpec(
    name="Docchi catalog",
    url="https://api.docchi.pl/v1/series/list",
    importer="docchi",
    required=False,
    license_note="Public catalogue API; slug, MAL ID and supplied title; upstream data terms apply.",
    supplemental=True,
)
ANIMELIB_SOURCE = MappingSourceSpec(
    name="AnimeLib catalog",
    url="https://api.cdnlibs.org/api/anime",
    importer="animelib",
    collection_interval_hours=_env_float(
        "MAPPINGS_ANIMELIB_INTERVAL_HOURS", 48.0, 24.0
    ),
    collection_mode="paginated",
    required=False,
    license_note="Public LibSocial catalogue; explicit IDs and supplied names; upstream data terms apply.",
    supplemental=True,
)
if _env_bool("MAPPINGS_ENABLE_DOCCHI", True):
    SOURCE_SPECS += (DOCCHI_SOURCE,)
if _env_bool("MAPPINGS_ENABLE_ANIMELIB", True):
    SOURCE_SPECS += (ANIMELIB_SOURCE,)

# YummyAnime's API is documented for personal use. Public redistribution
# requires provider permission. Configured by default; preflight gates requests.
if not os.environ.get("MAPPINGS_ENABLE_YUMMYANI", "").strip() or _env_bool(
    "MAPPINGS_ENABLE_YUMMYANI", True
):
    SOURCE_SPECS += (
        MappingSourceSpec(
            name="YummyAnime authorized catalogue",
            url="https://api.yani.tv/anime",
            importer="yummyani",
            credential_env="MAPPINGS_YUMMYANI_APPLICATION_TOKEN",
            permission_env="MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED",
            collection_interval_hours=_env_float(
                "MAPPINGS_YUMMYANI_INTERVAL_HOURS", 72.0, 24.0
            ),
            required=False,
            license_note="Provider permission required for public database use; own X-Application token required for collection.",
            collection_mode="paginated",
            supplemental=True,
        ),
    )


# Annict permits dataset redistribution only with individual permission.
if not os.environ.get("MAPPINGS_ENABLE_ANNICT", "").strip() or _env_bool(
    "MAPPINGS_ENABLE_ANNICT", True
):
    SOURCE_SPECS += (
        MappingSourceSpec(
            name="Annict authorized works catalogue",
            url="https://api.annict.com/v1/works",
            importer="annict_api",
            credential_env="MAPPINGS_ANNICT_ACCESS_TOKEN",
            permission_env="MAPPINGS_ANNICT_PERMISSION_CONFIRMED",
            collection_interval_hours=_env_float(
                "MAPPINGS_ANNICT_INTERVAL_HOURS", 168.0, 24.0
            ),
            required=False,
            license_note="Annict API Terms, Article 6: individual permission required for public dataset redistribution.",
            collection_mode="paginated",
            supplemental=True,
        ),
    )


# Authorized Kodik materials are many-to-one references, not title edges.
if not os.environ.get("MAPPINGS_ENABLE_KODIK", "").strip() or _env_bool(
    "MAPPINGS_ENABLE_KODIK", True
):
    SOURCE_SPECS += (
        MappingSourceSpec(
            name="Kodik authorized material catalogue",
            url="https://kodik-api.com/list",
            importer="kodik_materials",
            required=False,
            license_note="Provider-issued token and explicit redistribution permission required.",
            collection_mode="paginated",
            collection_interval_hours=168.0,
            credential_env="MAPPINGS_KODIK_API_TOKEN",
            permission_env="MAPPINGS_KODIK_PERMISSION_CONFIRMED",
            supplemental=True,
            reference_only=True,
        ),
        MappingSourceSpec(
            name="Kodik authorized translation directory",
            url="https://kodik-api.com/translations/v2",
            importer="kodik_translations",
            required=False,
            license_note="Provider-issued token and explicit redistribution permission required.",
            collection_mode="single",
            collection_interval_hours=168.0,
            credential_env="MAPPINGS_KODIK_API_TOKEN",
            permission_env="MAPPINGS_KODIK_PERMISSION_CONFIRMED",
            supplemental=True,
            reference_only=True,
        ),
    )


# Native catalogue APIs; no credentials required for the observed metadata methods.
for _provider, _display, _url, _interval in (
    ("animeon", "AnimeOn", "https://api.animeon.cloud/api/anime", 24.0),
    ("allanime", "AllAnime", "https://api.allanime.day/api", 168.0),
):
    _switch = f"MAPPINGS_ENABLE_{_provider.upper()}"
    if os.environ.get(_switch, "").strip() and not _env_bool(_switch, True):
        continue
    SOURCE_SPECS += (
        MappingSourceSpec(
            name=f"{_display} native metadata catalogue",
            url=_url,
            importer=_provider,
            required=False,
            license_note="ID metadata only; upstream access and redistribution terms apply.",
            collection_mode="paginated",
            collection_interval_hours=_env_float(
                f"MAPPINGS_{_provider.upper()}_INTERVAL_HOURS", _interval, 24.0
            ),
            supplemental=True,
        ),
    )


# Direct public metadata collectors. A source chooses its own transport;
# operators never supply an invented export API or toggle API authentication.
for _provider, _display, _url in (
    ("aniyan", "Aniyan", "https://aniyan.net"),
    ("anidream", "AniDream", "https://anidream.cc"),
    ("aninexus", "Aninexus", "https://aninexus.to"),
    ("animepahe", "animepahe", "https://animepahe.com"),
    ("animeunity", "AnimeUnity", "https://animeunity.cx"),
    ("animeonsen", "AnimeOnsen", "https://www.animeonsen.xyz"),
    ("animewho", "AnimeWho", "https://animewho.com"),
    ("hinatasoul", "HinataSoul", "https://hinatasoul.com"),
    ("witanime", "WitAnime", "https://witanime.pics"),
    ("miruro", "Miruro", "https://miruro.to"),
    ("tioanime", "TioAnime", "https://tioanime.com/directorio"),
):
    _switch = f"MAPPINGS_ENABLE_{_provider.upper()}"
    _default = _provider not in {
        "aniyan",
        "anidream",
        "aninexus",
        "animepahe",
        "animeunity",
        "animeonsen",
        "animewho",
        "hinatasoul",
        "witanime",
        "miruro",
    }
    if (
        not _env_bool(_switch, _default)
        if os.environ.get(_switch, "").strip()
        else not _default
    ):
        continue
    SOURCE_SPECS += (
        MappingSourceSpec(
            name=f"{_display} metadata catalogue",
            url=_url,
            importer=_provider,
            required=False,
            license_note="Public metadata only; upstream data and access terms apply.",
            collection_mode="paginated",
            collection_interval_hours=_env_float(
                f"MAPPINGS_{_provider.upper()}_INTERVAL_HOURS", 168.0, 24.0
            ),
            supplemental=True,
        ),
    )


# Explicit administrative suspension, independent of stale repository variables.
# Keep the specification for cache retention and future reactivation.
SUSPENDED_IMPORTERS = frozenset({"titles_proxer"})

# Independent title/alias catalogues. Full collection and public redistribution
# must be explicitly allowed by the provider; credentials are not permission.
from anime_mapping_db.config.title_catalogue_specs import CATALOGUES

for _importer, (_provider, _url, _mode) in CATALOGUES.items():
    _source = (
        "ANILIBERTY_FRANCHISES"
        if _importer == "titles_aniliberty_franchises"
        else "SORULY_CHINESE"
        if _importer == "titles_soruly_chinese"
        else "BSTO"
        if _importer == "titles_bsto"
        else "ONWAVE_TELEGRAM"
        if _importer == "titles_onwave_telegram"
        else "DUBLYAZHNAYA"
        if _importer == "titles_dublyazhnaya"
        else "DUBLYAZHNAYA_TELEGRAM"
        if _importer == "titles_dublyazhnaya_telegram"
        else "FRANIME"
        if _importer == "titles_franime"
        else _provider.upper()
    )
    _switch = f"MAPPINGS_ENABLE_{_source}_TITLES"
    _default = _provider not in {
        "aniliberty_franchise",
        "tmdb_movie",
        "tmdb_tv",
        "onwave_telegram_topic",
        "dublyazhnaya_telegram_title",
        "animeyard",
        "voiranime",
        "tsukuyomi",
    }
    _enabled = (
        _env_bool(_switch, _default)
        if os.environ.get(_switch, "").strip()
        else _default
    )
    if (_importer not in SUSPENDED_IMPORTERS and not _enabled) or (
        _importer in {"titles_onwave_telegram", "titles_dublyazhnaya_telegram"}
        and os.environ.get(f"MAPPINGS_{_source}_TITLES_PERMISSION_CONFIRMED") != "1"
    ):
        continue
    SOURCE_SPECS += (
        MappingSourceSpec(
            name="soruly/anilist-chinese"
            if _importer == "titles_soruly_chinese"
            else "BS.to title and season catalogue"
            if _importer == "titles_bsto"
            else "Dublyazhnaya official anime portfolio"
            if _importer == "titles_dublyazhnaya"
            else f"{_provider.upper()} title and alias catalogue",
            url=_url,
            importer=_importer,
            required=False,
            license_note=(
                "Wikidata structured labels and aliases, CC0; known QIDs only."
                if _provider == "wikidata"
                else "MIT repository; confirm data redistribution rights separately."
                if _importer == "titles_soruly_chinese"
                else "Only IDs and names; explicit provider permission for bulk collection and redistribution required."
            ),
            collection_mode=_mode,
            collection_interval_hours=24.0
            if _importer
            in {
                "titles_anixart",
                "titles_onwave",
                "titles_onwave_telegram",
                "titles_dublyazhnaya_telegram",
            }
            else 168.0,
            credential_env={
                "onwave_telegram_topic": "MAPPINGS_TELEGRAM_SESSION",
                "dublyazhnaya_telegram_title": "MAPPINGS_TELEGRAM_SESSION",
                "proxer": "MAPPINGS_PROXER_API_KEY",
                "mal": "MAPPINGS_MAL_CLIENT_ID",
                "simkl": "MAPPINGS_SIMKL_CLIENT_ID",
                "tmdb_movie": "MAPPINGS_TMDB_ACCESS_TOKEN",
                "tmdb_tv": "MAPPINGS_TMDB_ACCESS_TOKEN",
            }.get(_provider),
            permission_env=(
                None
                if _provider == "wikidata"
                else f"MAPPINGS_{_source}_TITLES_PERMISSION_CONFIRMED"
            ),
            supplemental=True,
            reference_only=True,
        ),
    )


# Aggregate exports may repeat existing upstream mappings; use them only
# to fill missing IDs after two already accepted direct anchors agree.
if _env_bool("MAPPINGS_ENABLE_ANIMAP_ID", True):
    SOURCE_SPECS += (
        MappingSourceSpec(
            name="animap.id mapping export",
            url="https://animap.id/api/v1/map",
            importer="animap_id",
            required=False,
            license_note="Public bulk export; provider allows reuse subject to upstream data terms.",
            collection_interval_hours=48,
            supplemental=True,
        ),
    )
if _env_bool("MAPPINGS_ENABLE_ATHANASSO", True):
    SOURCE_SPECS += (
        MappingSourceSpec(
            name="athanasso/anime-offline-database",
            url="https://github.com/athanasso/anime-offline-database/releases/latest/download/anime-offline-database-minified.json",
            importer="athanasso",
            required=False,
            license_note="ODbL-1.0 dataset; derived from Fribb and other upstream sources.",
            collection_interval_hours=168,
            supplemental=True,
        ),
    )


def source_preflight(spec: MappingSourceSpec) -> str | None:
    """Return a non-sensitive skip reason, never a credential value."""
    if spec.importer in SUSPENDED_IMPORTERS:
        return "source_suspended"
    if not spec.url:
        return "missing_source_url"
    if spec.credential_env and not os.environ.get(spec.credential_env, "").strip():
        return "missing_api_key"
    telegram_group_keys = {
        "titles_onwave_telegram": "MAPPINGS_ONWAVE_TELEGRAM_GROUP_ID",
        "titles_dublyazhnaya_telegram": "MAPPINGS_DUBLYAZHNAYA_TELEGRAM_GROUP_ID",
    }
    if group_key := telegram_group_keys.get(spec.importer):
        required = (
            "MAPPINGS_TELEGRAM_API_ID",
            "MAPPINGS_TELEGRAM_API_HASH",
            "MAPPINGS_TELEGRAM_SESSION",
            group_key,
        )
        if any(not os.environ.get(key, "").strip() for key in required):
            return "missing_api_key"
    if spec.permission_env and os.environ.get(spec.permission_env) != "1":
        return "permission_not_confirmed"
    if (
        spec.importer == "titles_anixart"
        and not os.environ.get("MAPPINGS_ANIXART_RELEASE_IDS", "").strip()
    ):
        return "missing_source_ids"
    return None
