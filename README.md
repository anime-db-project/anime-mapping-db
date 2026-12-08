> **AI-assisted project:** Developed with the assistance of AI.

<p align="center">
  <strong>English</strong> · <a href="docs/README.ru.md">Русский</a> · <a href="docs/README.ja.md">日本語</a> · <a href="docs/README.de.md">Deutsch</a> · <a href="docs/README.es.md">Español</a> · <a href="docs/README.fr.md">Français</a> · <a href="docs/README.it.md">Italiano</a>
</p>

# anime-mapping-db

[![CI](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml)
[![Releases](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/release.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/releases)
[![Python](https://img.shields.io/badge/Python-3.11--3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license](https://img.shields.io/badge/Code-Apache%202.0-D22128.svg)](LICENSE)
[![Data license](https://img.shields.io/badge/Data-Upstream%20terms-555555.svg)](DATA_LICENSE.md)

A reusable, evidence-aware SQLite catalogue for linking anime identifiers across services. It preserves stable AMDB identities, provider-native references, aliases, and mapping uncertainty instead of treating every related ID as interchangeable.

<a name="database-overview"></a>

<!-- BEGIN AUTO-GENERATED DATABASE STATS -->
## Database at a glance

This release contains **35,201 indexed AMDB identity groups**. This measures indexed identity groups, **not a verified count of distinct anime works**.

| Metric | Value |
| --- | ---: |
| Indexed AMDB identity groups | **35,201** |
| Provider ID namespaces | **73** |
| Source datasets | **58** |
| Accepted mapping edges | **1,357,394** |
| Safe directed export routes | **2,644,980** |
| Ambiguous mapping routes | **23,345** |
| Source records | **928,258** |
| Evidence relationships | **2,482,509** |
| Runtime SQLite size | **210.2 MiB** |
| Compressed SQLite size | **54.7 MiB** |

<a name="database-ambiguity"></a>

<details>
<summary>Ambiguous mappings and scope differences</summary>

An ambiguous route means one source ID has multiple accepted candidates in a target namespace, not that several unrelated titles are incorrectly mapped. Different series/season boundaries, split seasons, specials, episode ranges and compilations can legitimately cause such relations. Stale or inconsistent upstream mappings are also possible. Ambiguous automatic lookups remain blocked; the original evidence is retained.

Affected external IDs: **12,396**. Duplicate (provider, ID) node keys: **0**. Confirmed mapping errors: not established.

### Documented scope differences

| Metric | Value |
| --- | ---: |
| Series / different seasons | **7,872** |
| Parts of one season | **211** |
| Special / other episode buckets | **716** |
| Disjoint episode ranges | **104** |
| Disjoint movie episode ranges | **0** |
| Scope evidence present, reason not established | **7,017** |
| No supported scope evidence | **7,425** |

Specific categories require explicit scope evidence for every candidate in one dataset. They describe the structure of the mapping, not independently verified correctness.

</details>

<a name="database-performance"></a>

<details>
<summary>Local lookup performance</summary>

| Metric | Per call | Open session |
| --- | ---: | ---: |
| Median lookup | **1.210 ms** | **0.051 ms** |
| Mean lookup | **1.216 ms** | **0.055 ms** |
| p95 lookup | **1.263 ms** | **0.085 ms** |
| p99 lookup | **1.316 ms** | **0.110 ms** |
| Sequential queries per second | **822** | **18,232** |

Session setup and warmup excluded; identical results verified.

| Operation — Median (ms) | Per call | Open session |
| --- | ---: | ---: |
| Title names | **1.104 ms** | **0.033 ms** |
| Title search | **1.042 ms** | **0.031 ms** |
| Search by language | **1.056 ms** | **0.035 ms** |
| AMDB group | **1.069 ms** | **0.034 ms** |

Warm-cache, sequential, read-only MappingResolver calls against the released SQLite on Linux / Python 3.12 / SQLite 3.46.1. 300 IDs × 2 rounds. Not network/API latency.

Benchmark results depend on hardware (CPU, RAM and storage), operating system, SQLite/Python versions, cache state and concurrent load. These measurements describe the tested environment, not guaranteed performance.

</details>

Release snapshot: **2026-12-08**, [v2026.12.08.70](https://github.com/anime-db-project/anime-mapping-db/releases/tag/v2026.12.08.70). [Current release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json).

<!-- END AUTO-GENERATED DATABASE STATS -->

<a id="start-here"></a>

**Start here.** Download a verified [SQLite release](https://github.com/anime-db-project/anime-mapping-db/releases/latest) and use the read-only resolver, direct SQL, or compressed TSV/JSONL exports. Read the mapping rules before assuming that two provider IDs describe exactly the same scope.

<a id="contents"></a>

<details>
<summary><strong>Contents and navigation</strong></summary>

The overview remains visible; select a topic to expand its details.

- [Database statistics](#database-overview)
- [Key paths](#start-here)
- **Using the project**
  - [Features](#section-01)
  - [Extended JSON lookup](#section-02)
  - [Identity and matching rules](#section-03)
  - [Data sources](#section-04)
  - [Typed identifiers and references](#section-05)
  - [AnimeOn and AllAnime](#section-06)
  - [MALSync native catalogue collection](#section-07)
  - [Input pipeline and provenance](#section-08)
  - [Database design](#section-09)
- **Architecture, data and operations**
  - [Quick start](#section-10)
  - [Using the resolver](#section-11)
  - [Ways to use the database](#section-12)
  - [Confidence and ambiguous mappings](#section-13)
  - [Database and releases](#section-14)
  - [Release assets and consumption](#section-15)
  - [Validation and development](#section-16)
  - [Documentation](#section-17)
  - [License and attribution](#section-18)
- **Additional technical references**
  - [Complete identifier inventory](#section-19)
  - [Additional direct title catalogues](#section-20)
  - [Reuse read connections for batches](#section-21)
  - [Modular SQLite and portable exports](#section-22)
  - [Reading the evidence database](#section-23)
  - [Collector configuration](#section-24)
  - [Title language normalization](#section-25)
  - [Title card URLs](#section-26)
  - [Curated and automatically discovered source URLs](#section-27)
  - [Scoped AMDB associations and conservative graph enrichment](#section-28)

</details>

**Reference and usage guides.** The most useful sections are open. Larger inventories and advanced references can be expanded as needed.

<a name="features"></a>
<a name="section-01"></a>

## Features

- Stable `amdb:<anchor_id>` identifiers across database rebuilds.
- Cross-provider mappings with evidence-aware confidence and conservative conflict handling.
- Direct-only, ambiguity-safe resolver instead of unrestricted graph traversal.
- Separate compact runtime database and detailed evidence database.
- Versioned GitHub Releases with compressed databases, text exports, manifests, and checksums.

<a name="extended-json-lookup"></a>
<a name="section-02"></a>

## Extended JSON lookup

`python -m anime_mapping_db resolve-json mal 1 --db mappings.db`

Returns stable AMDB membership separately from direct mappings, source-attributed names, typed aliases, labels, scoped references and related Kodik materials/translations. It does not turn related objects into equivalent anime IDs. Wikidata labels and aliases (CC0) refresh for existing QIDs, using the public entity API without a token. AniDB title XML is downloaded without an API client; source-specific redistribution conditions still apply.

<a name="identity-and-matching-rules"></a>
<a name="section-03"></a>

## Identity and matching rules

Anime Mapping DB provides `amdb:<anchor_id>` as a project-owned, stable title identity, independent of MAL, AniList or any other external catalog. A consumer may store this ID across rebuilds. By contrast, the SQLite `entity_id` is a dense internal key scoped to one database build and must never be persisted as a public identity.

Concrete provider IDs are stored as `(provider, external_id)` nodes. A verified set of nodes may belong to one project entity, but the builder will not allow two distinct IDs from the same provider to be collapsed into the same entity. Ambiguous evidence or directional conflicts leave routes unresolved rather than guessing.

During rebuilds, existing anchors are retained for matching or enriched entities. Legitimate merges preserve a surviving anchor and record redirects; splits assign new anchors to newly separated components without recycling retired IDs. This is essential when companion databases refer to anime independently of a particular mapping release.

```text
(provider, external_id) ──accepted edge── (provider, external_id)
          \                         /
           \── stable amdb:<anchor_id> ──/
                   │
              anchor redirects
```

<a name="data-sources"></a>
<a name="section-04"></a>

<details>
<summary><strong>Data sources</strong></summary>

New permission-gated metadata collectors: An1me (WordPress ID and slug), AnimeZone, FrixySubs, AnimeXin, Anoboye, DonghuaStream, Lucifer Donghua, FRAnime (series/season keys and observed numeric values with unverified origin), AnimeAV1, Latanime, MonosChinos and AnimeONE (separate from AnimeOn). Proxer requires the GitHub secret `MAPPINGS_PROXER_API_KEY` and provider permission. Animeyard and Voiranime are optional, disabled by default. AniZone uses its public Livewire cursor catalogue (embedded JSON, then normal pagination), with native IDs, titles and aliases. Tsukuyomi uses the public client's browse schema (six-character ID, full slug and explicit MAL reference); its collector is disabled by default because robots.txt disallows /api/. Set both MAPPINGS_ENABLE_TSUKUYOMI_TITLES=1 and MAPPINGS_TSUKUYOMI_TITLES_PERMISSION_CONFIRMED=1 only with explicit provider authorization for automated browse access and redistribution. This authorizes only the metadata browse route against the generic wildcard /api/ rule; specific restrictions and HTTP access denials remain enforced; the reported API total is not an audited unique-title count. Set `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1` after obtaining collection and redistribution permission. The optional switch is `MAPPINGS_ENABLE_<SOURCE>_TITLES`. All native claims remain references, not automatic equivalence edges.

**Proxer collection is suspended indefinitely** pending the provider's replacement API and confirmed authorization. The collector, ID namespace, links and previously validated snapshots are retained; credentials and enable variables cannot override the suspension.

Telegram collectors are disabled by default. OnWave uses forum topics; Dublyazhnaya uses title metadata from [DUB] MKV filenames and group-scoped message IDs, not media downloads. Both require explicit enable and redistribution consent (`MAPPINGS_ENABLE_ONWAVE_TELEGRAM_TITLES=1` or `MAPPINGS_ENABLE_DUBLYAZHNAYA_TELEGRAM_TITLES=1`, plus the corresponding `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1`). Use secrets `MAPPINGS_TELEGRAM_API_ID`, `MAPPINGS_TELEGRAM_API_HASH`, `MAPPINGS_TELEGRAM_SESSION` (an authorized Telethon StringSession) and the respective `MAPPINGS_ONWAVE_TELEGRAM_GROUP_ID` or `MAPPINGS_DUBLYAZHNAYA_TELEGRAM_GROUP_ID`. Existing local session files are not uploaded. No sender metadata, messages' free-form text or media are exported.

The [Dublyazhnaya studio portfolio](https://dublyajnaya.studio/) supplies Russian anime/donghua names and explicit Kinopoisk card IDs through public JSON. No studio-native title ID is asserted; dramas and shows are excluded. Set `MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED=1` after obtaining collection and redistribution permission. The optional switch is `MAPPINGS_ENABLE_DUBLYAZHNAYA_TITLES`.

- [AnimeOn](https://api.animeon.cloud/api/anime) — native catalogue, scoped IDs, slugs and names.
- [AllAnime](https://api.allanime.day/api) — GraphQL IDs and names; full live catalogue collection not yet verified.
- [MyAnimeList](https://myanimelist.net/apiconfig/references/api/v2) — official ranking API, title/alternative_titles; provider-issued client ID.
- [Shikimori](https://shikimori.io/api/graphql) — GraphQL ID and localized names, synonyms.
- [Kitsu](https://kitsu.io/api/edge/anime) — JSON:API title fields, aliases and explicit mappings.
- [AniList](https://docs.anilist.co/guide/terms-of-use) — GraphQL title fields, aliases and MAL ID; mass collection prohibited without explicit permission.
- [soruly/anilist-chinese](https://github.com/soruly/anilist-chinese) — Chinese titles and synonyms by AniList ID (JSON dump; no new mapping edges).
- [AnimeGo](https://animego.me/anime) — Public title cards: numeric ID, slug, names, aliases, URL and explicit external references only. Graph promotion disabled until live verification.
- OnWave — Public paginated catalogue, native IDs, names and explicit Shikimori references. Full list first, up to 800 detail records per daily collection; references only until verified.
- AnimeVost — Public sitemap, native numeric IDs and slug aliases. Detail collection is separately permission-gated; stops on denial. No inferred names from slugs.
- [Anixart](https://anixart-app.com) — Public release cards, numeric IDs, original/localized titles and aliases. Set `MAPPINGS_ANIXART_RELEASE_IDS` to known authorized IDs (comma-separated), and `MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED=1` only with actual collection and redistribution authorization. Up to 100 cards per daily run; no complete catalogue index or mobile API is used. A unique existing component with at least two distinct exact normalized names and matching year, format and total episodes may receive a missing Anixart ID; uncertain records remain independent.
- BS.to — Series and season IDs are separate; explicit anime genre required. No alternate-host fallback; live collection not verified.

For these sources, confirm the applicable collection/redistribution rights with the respective permission variable; AnimeVost detail collection requires the separate additional confirmation. `MAPPINGS_ONWAVE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_BSTO_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED=1`.

**Language inference retains reported labels: title_name_language_claims exposes source_language and language_basis. Unresolved or conflicting languages remain und.**

Permission: `MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEGO_TITLES_PERMISSION_CONFIRMED=1` (only with applicable authorization).
- [AniDB](https://anidb.net/api/anime-titles.xml.gz) — official multilingual title dump.
- [AniSearch](https://api.anisearch.com) — targeted metadata projection for known IDs; incremental, not a discovered complete catalogue.
- [IMDb](https://developer.imdb.com/non-commercial-datasets/) — official title.basics and title.akas dumps restricted to existing anime-associated IMDb IDs; title.ratings (used by the bot) contains no names.

New direct title collectors are permission-gated: `MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1` only with actual authorization for collection and redistribution. MAL additionally needs `MAPPINGS_MAL_CLIENT_ID` as a secret. All are implemented, fixture-tested; full live verification is not claimed. Names remain source-attributed in `title_names`; `title_languages` and `title_source_languages` expose observed language coverage, and `title_catalogue_ids` retains IDs even when the graph cannot match them. `title_catalogue_references` preserves explicit provider references separately from equivalence. No dependency on anime-db. Only ID/name/alias fields are retained. Collection and release are manual.


The builder combines configured inputs, including direct mapping datasets and strictly validated supplemental catalogs. Supplemental records cannot establish new anime identities without independent anchor confirmation; exact inputs and their licensing are tracked in the release manifest.

- [animap.id](https://animap.id/docs/map) — single-request mapping export, checked every 48 hours; missing catalogue IDs only, with two existing direct anchors.
- [athanasso/anime-offline-database](https://github.com/athanasso/anime-offline-database) — weekly ODbL-1.0 export; derived mappings, no independent vote.
- [Fribb/anime-lists](https://github.com/Fribb/anime-lists)
- [Kometa-Team/Anime-IDs](https://github.com/Kometa-Team/Anime-IDs)
- [Anime-Lists/anime-lists](https://github.com/Anime-Lists/anime-lists)
- [cplieger/animap](https://github.com/cplieger/animap)
- [cedya77/anime-offline-database](https://github.com/cedya77/anime-offline-database)
- [anibridge/anibridge-mappings](https://github.com/anibridge/anibridge-mappings)
- [Wikidata / Bahamut](https://www.wikidata.org/)
- [rensetsu/db.notify.rensetsu-mirai](https://github.com/rensetsu/db.notify.rensetsu-mirai)
- [kawaiioverflow/arm](https://github.com/kawaiioverflow/arm)
- [rensetsu/db.trakt.extended-anitrakt (TV and movies)](https://github.com/rensetsu/db.trakt.extended-anitrakt)
- [rensetsu/db.rensetsu.public-dump (AnimeThemes)](https://github.com/rensetsu/db.rensetsu.public-dump)
- [anime-and-manga/lists](https://github.com/anime-and-manga/lists)
- [shinkro/community-mapping](https://github.com/shinkro/community-mapping)
- [notseteve/AnimeAggregations](https://github.com/notseteve/AnimeAggregations)
- [Wikidata multi-ID](https://www.wikidata.org/)
  - Extended streaming IDs: Netflix, Disney+, Hulu, and the two distinct Prime Video schemes. Only already-confirmed identities are enriched.
- [nattadasu/animeApi](https://github.com/nattadasu/animeApi)
- [anilifecommunity/media-index](https://github.com/anilifecommunity/media-index) — missing Bangumi, Kitsu and Simkl IDs only; two conflict-free existing anchors and snapshot-wide ambiguity checks are required. TVDB/TMDB are excluded. Upstream data terms still apply; see [third-party notices](THIRD_PARTY_NOTICES.md).
- [AniLiberty API](https://api.anilibria.app/api/docs/v1/) — numeric release IDs attached to existing explicit MAL/Shikimori references; conflicting or duplicate claims are excluded.
- [notwindstone/MALToAnything](https://github.com/notwindstone/MALToAnything) — historical API-derived SovetRomantica IDs, attached via explicit Shikimori references.
- [MALSync](https://github.com/MALSync/MALSync) — explicit MAL season overrides for Crunchyroll and Netflix; separate season namespaces, no episode offsets. The daily collector also audits all upstream anime adapters and saves `malsync-inventory` separately from release inputs; test expectations are never mapping evidence.
- [Anime365](https://github.com/ragedrugg/anime365) — native numeric series IDs with explicit MAL references, discovered through the MALSync adapter.
- [Docchi](https://docchi.pl/) / [AnimeLib](https://animelib.org/) — native catalogue IDs; ADKami remains under audit.
- [YummyAnime / Yani](https://api.yani.tv/swagger) — optional metadata collector, configured by default, requires permission and token (`MAPPINGS_ENABLE_YUMMYANI=1`, `MAPPINGS_YUMMYANI_APPLICATION_TOKEN`). Scheduled collection and release are enabled; manual workflows remain available. Native paginated sources use minimum intervals of 48 hours (Anime365/AnimeLib) or 72 hours (YummyAnime); configure with `MAPPINGS_ANIME365_INTERVAL_HOURS`, `MAPPINGS_ANIMELIB_INTERVAL_HOURS`, `MAPPINGS_YUMMYANI_INTERVAL_HOURS`. Deferred sources retain their previous snapshots. Manual `force_all_sources` ignores intervals, not rate limits or authorization. `MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED=1`.
- [Annict](https://annict.com/en/terms/api) — Annict works API — explicit MAL cross-references, refresh every 168 hours. Configured by default; no network collection without the read-only `MAPPINGS_ANNICT_ACCESS_TOKEN` secret and provider permission (`MAPPINGS_ANNICT_PERMISSION_CONFIRMED=1`).
- Kodik — authorized paginated material catalogue and independent `/translations/v2` directory (separate from title identity mappings). Uses `MAPPINGS_KODIK_API_TOKEN` and `MAPPINGS_KODIK_PERMISSION_CONFIRMED=1`; without either the collectors skip without network access.

Optional [media-index](https://github.com/anilifecommunity/media-index) enrichment is disabled by default pending upstream data-rights review. After confirming the applicable rights, use `MAPPINGS_ENABLE_MEDIA_INDEX=1` with a fresh, separate build directory. It imports only missing Bangumi, Kitsu and Simkl IDs, requires two conflict-free existing anchors, and rejects cross-record ambiguities; TVDB/TMDB series IDs are excluded.
- [rensetsu/db.rensetsu.public-dump (SilverYasha)](https://github.com/rensetsu/db.rensetsu.public-dump)

An `amdb:<anchor_id>` is a durable title identifier; provider IDs are aliases backed by evidence, while internal `entity_id` values are build-local. Conflicting source-to-target matches are not silently selected. [Identity contract](docs/IDENTITY.md).

</details>

<a name="typed-identifiers-and-references"></a>
<a name="section-05"></a>

<details>
<summary><strong>Typed identifiers and references</strong></summary>

SQLite retains the legacy one-to-one identity graph and stable AMDB IDs. New
release databases normalize the source dictionary into `source_namespaces`
and `source_identifier_keys`. The public `source_identifier_types` view
separates the source, entity type and ID representation. The old
`identifier_namespaces` relation is a compatibility view; existing graph
keys and lookup routes are preserved.

Query `typed_identifier_registry`, `typed_identifier_aliases`,
`typed_identifier_labels` and `typed_source_references` for source-centric
identifiers and references. Historical aliases are retained, and ambiguous
reused aliases or overlapping ID/slug values do not resolve automatically.
Kodik materials and translation IDs/names remain scoped references, not
anime equivalence, and require a provider-issued token and confirmed permission.

```python
from pathlib import Path
from anime_mapping_db import IdentifierResolver

resolver = IdentifierResolver(Path("mappings.db"))
print(resolver.canonical("animeon", "magicheskaya-bitva-40748", id_type="slug"))
print(resolver.identifiers("animeon", "magicheskaya-bitva-40748", id_type="slug"))
# Legacy alias lookups still work.
print(resolver.related("shikimori", "40748"))
print(resolver.labels("kodik_translation", "10"))
```

</details>

<a name="animeon-and-allanime"></a>
<a name="section-06"></a>

<details>
<summary><strong>AnimeOn and AllAnime</strong></summary>

AnimeOn uses its native paginated catalogue (50 titles per page), plus up to 1,500 detail requests per collection, resuming from the previous successful snapshot. Title IDs and explicit Shikimori references are imported conservatively. Detail metadata preserves IMDb, Kinopoisk, Kodik material IDs, and other explicitly supplied supported ID fields in the indexed `source_references` table of both SQLite databases. These references are not equivalence edges: series-level IDs may repeat across seasons. Detail rows refresh after 30 days. AllAnime uses its native GraphQL metadata query with `_id`, `malId` and `aniListId`, collecting the advertised `sub` catalogue with adult and unknown entries excluded; the observed 5,000 limit is not proof of a complete global catalogue. Both collectors default to enabled, require no keys for the observed endpoints, and stop on schema drift, access denial or incomplete pagination. Public redistribution remains subject to upstream terms. No video or playback data is retained.

```sql
SELECT target_provider, target_id, relation_scope
FROM source_references
WHERE source_provider = 'animeon' AND source_id = ?;
```

</details>

<a name="malsync-native-catalogue-collection"></a>
<a name="section-07"></a>

<details>
<summary><strong>MALSync native catalogue collection</strong></summary>

Each source has a fixed collection method. Anime365, Docchi, AnimeLib and YummyAnime use their native APIs; Crunchyroll and Netflix retain explicit public MALSync season overrides. TioAnime uses its paginated directory. AnimeUnity uses its native paginated archive API and explicit title-page MAL references. Aniyan, AniDream, Aninexus, animepahe, AnimeOnsen, AnimeWho, HinataSoul, WitAnime and Miruro use direct title-page metadata discovered through public sitemaps, with per-source extractors based on upstream MALSync adapters. A live bounded GitHub Actions audit found access or index failures for these sources; none has completed a live full collection yet. TioAnime's directory was accessible. These web collectors are implemented but full live catalogue access is not yet verified. They stop on robots restrictions, inaccessible pages, missing catalogue indexes or unrecognized metadata. No playback or episode links are collected. ADKami, AnimeKO, Animeworld, FireAnime, Gojo, AniKoto and AnimeStream remain audit candidates until a valid accessible catalogue and safe identity scope are established. No custom API gateway or user-supplied export URLs. A collector is enabled by default; optional settings are `MAPPINGS_ENABLE_<PROVIDER>=0` and `MAPPINGS_<PROVIDER>_INTERVAL_HOURS`. Existing documented API credentials remain GitHub Secrets. Public redistribution must respect upstream terms.

</details>

<a name="input-pipeline-and-provenance"></a>
<a name="section-08"></a>

<details>
<summary><strong>Input pipeline and provenance</strong></summary>

The builder imports public bulk datasets and creates evidence records before materializing a runtime mapping graph. Input records carry source identity and evidence-group lineage. Correlated mirrors do not automatically count as independent sources.

Direct inputs can establish evidence-backed edges; supplemental catalogs such as AnimeAPI, AnimeAggregations, AnimeThemes reference data and multi-ID Wikidata enrich already anchored entities only after validation against at least two existing non-conflicting anchors. This avoids treating an adaptation, TV season or whole franchise as the same title.

Source fetching, hashes and versions are recorded in the release manifest. The canonical input configuration lives in `anime_mapping_db/config.py`. No third-party runtime REST API is needed to resolve IDs; the distributed SQLite database is read locally.

```text
1. Collect public datasets
2. Group evidence by independent lineage
3. Score and validate direct ID relationships
4. Resolve conflicts and stable AMDB identities
5. Audit, compact and package release assets
```

</details>

<a name="database-design"></a>
<a name="section-09"></a>

<details>
<summary><strong>Database design</strong></summary>

The compact runtime `mappings.db` stores the resolver's nodes, accepted/candidate edges, directional conflicts, stable entities, redirects and optional manual overrides. It is optimized for indexed direct lookups, not for exploring every possible transitive path.

The separate `mappings-evidence.db` records datasets, source observations, evidence groups and original relationships used to justify edges. Applications that only resolve identifiers can omit the evidence database. Since compact-v7, the published evidence database stores only provenance and references the corresponding runtime for nodes, titles, URLs and shared catalogues. Both are built and checked before distribution. The writable ingestion database still uses a temporary node table for foreign-key validation.

```text
mappings.db
  metadata · nodes · edges · conflicts
  entities · entity_nodes · anchor_redirects
  mapping_overrides · mapping_override_history

mappings-evidence.db
  metadata · datasets · evidence_groups · records · record_nodes
  paired runtime provides nodes and edge_evidence (TEMP views)
```

</details>

<a name="quick-start"></a>
<a name="section-10"></a>

## Quick start

Python 3.11+:

```bash
git clone https://github.com/anime-db-project/anime-mapping-db.git
cd anime-mapping-db
python -m pip install -e .
python -m anime_mapping_db build --force
python -m anime_mapping_db status
```

Collection runs daily at 00:17 UTC and release builds at 04:17 UTC. Manual runs remain available: `collect-sources.yml` saves validated source snapshots; with `publish_release` enabled it invokes the release workflow for the exact same snapshot. Unchanged fingerprints and storage profiles skip the build and publication. For a local offline build:

```bash
python -m anime_mapping_db.pipeline.snapshots collect --directory snapshots
python -m anime_mapping_db build --snapshot-dir snapshots
```

<a name="using-the-resolver"></a>
<a name="section-11"></a>

## Using the resolver

A lookup starts with a source namespace and an external ID. It returns only independently accepted, unambiguous direct targets. For example, the same number used by MAL and AniList has no relationship unless an evidence-backed mapping explicitly connects them.

Use the Python resolver in an application, or query `mappings.db` using SQLite. Canonical `amdb` identities are available through the entity/anchor tables; the resolver's direct provider lookup should not be replaced with unrestricted recursive joins.

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("data/mappings/mappings.db")
ids = resolver.resolve({"mal": "1"})
print(ids)
```

```bash
python -m anime_mapping_db status
python -m anime_mapping_db build --force
python -m anime_mapping_db anchors
python -m anime_mapping_db package-release --tag v1.0.0 --output release
```

<a name="ways-to-use-the-database"></a>
<a name="section-12"></a>

## Ways to use the database

The release artifacts are ordinary files; applications do not need to run the dataset builder or keep an API token just to perform local ID lookups. Choose a consumption method based on your application:

- **Python integration.** Use `MappingResolver` to obtain conservative cross-provider IDs in a bot, scraper or catalog.
- **SQLite directly.** Use the built-in SQLite library of Python, Rust, Go, Node.js or another language; the schema is documented and read-only queries need no network calls.
- **Portable ETL and analytics.** Load `mappings.tsv.zst` or `mappings.jsonl.zst` into data-processing pipelines, indexes or other database engines.
- **Stable references across projects.** Persist `amdb:<anchor_id>` in a media catalog and join to another project using that shared identity.
- **Provenance and reviews.** Inspect the separately published evidence database when validating suspicious mappings, attribution or importer behavior.

Download the published SQLite file directly (no compilation required):

```bash
curl -fL -o mappings.db \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db
```

Use the project's Python resolver after installing the repository (`python -m pip install -e .`):

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("mappings.db")
if resolver.available:
    matches = resolver.resolve({"mal": "1"})
    print(matches)  # Verified, direct and conflict-safe provider IDs
```

Query the stable AMDB identity and its member IDs using the standard Python `sqlite3` module, without installing the package:

```python
import sqlite3

with sqlite3.connect("file:mappings.db?mode=ro", uri=True) as db:
    rows = db.execute("""
        SELECT entity.anchor_id, other.provider, other.external_id
        FROM nodes AS seed
        JOIN entity_nodes AS seed_member ON seed_member.node_id = seed.id
        JOIN entities AS entity ON entity.entity_id = seed_member.entity_id
        JOIN entity_nodes AS member ON member.entity_id = entity.entity_id
        JOIN nodes AS other ON other.id = member.node_id
        WHERE seed.provider = ? AND seed.external_id = ?
        ORDER BY other.provider, other.external_id
    """, ("mal", "1")).fetchall()

for anchor_id, provider, external_id in rows:
    print(f"amdb:{anchor_id}", provider, external_id)
```

This second example traverses the conservative **AMDB entity membership**, not the stricter single-hop resolver output. Use `MappingResolver.resolve()` when you need the project's conflict-filtered direct routes. Persist `anchor_id`, not build-local `entity_id`.

To process resolver-safe text exports, download the TSV or JSONL asset and decompress it with `zstd`; the fields are documented in the release section.

```bash
curl -fL -o mappings.tsv.zst \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.tsv.zst
zstd -dc mappings.tsv.zst | head -n 5
```

If using both databases, pin compatible release versions and verify checksums/manifest metadata before joining records.

<a name="confidence-and-ambiguous-mappings"></a>
<a name="section-13"></a>

<details>
<summary><strong>Confidence and ambiguous mappings</strong></summary>

Evidence-aware confidence combines the strongest source weight, distinct evidence groups and corroborating records. A strong enough single source or two independent evidence groups can establish an accepted edge. Lower-confidence relationships remain candidates and are not exposed as safe direct routes.

Ambiguous mapping routes are directional: `A → provider B` may be ambiguous while an independently safe reverse lookup remains valid. Manual overrides can accept or reject a specific mapping and are stored with audit history. An override should be reviewed carefully because downstream applications may reuse the same cross-ID edge.

The existing SQL table `conflicts` and manifest count `conflicts` remain compatible. The count measures source-ID → target-namespace directions with multiple accepted candidates, not erroneous titles. The runtime view `ambiguous_mapping_routes` adds a documented scope category; `typed_ambiguity_relations` exposes per-candidate scope and closed episode-range sets from AniBridge, Anime-Lists and Animap, with snapshot provenance in `ambiguity_source_snapshots`. Range sets do not encode an exact episode-to-episode alignment. Unsupported/open-ended episode expressions are not guessed. `partial_scope` means scope evidence exists but no supported classification is established; `unknown_scope` means no supported scope evidence. Specific categories require all candidates in a single dataset and distinguish disjoint season buckets or disjoint episode ranges. These are associations, never new identity edges. No duplicate title, stale mapping, compilation or confirmed error is inferred from names, weights or candidate counts.

Use `AmbiguityResolver(db).routes_for(provider, id)` to retrieve explanations, or the `ambiguity_routes` field of `resolve-json`. Ordinary mapping lookup and AMDB grouping are unchanged. The release manifest reports the breakdown in `ambiguity`; the generated statistics show only published values.

```text
confidence = min(100,
    max_weight
    + 8 × (distinct_evidence_groups - 1)
    + 2 × min(5, evidence_count - distinct_evidence_groups)
)

accepted: max_weight >= 80 OR distinct_evidence_groups >= 2
candidate: unconfirmed relationships
```

</details>

<a name="database-and-releases"></a>
<a name="section-14"></a>

## Database and releases

Download `mappings.db.zst` and `manifest.json` from the latest Release for applications. `mappings-evidence.db.zst` holds detailed provenance; `mappings.tsv.zst` and `mappings.jsonl.zst` are portable exports. Scheduled releases are published when inputs change, with other builds available on code changes and manual dispatch. Retention keeps the ten newest published dated data releases (including the protected GitHub latest release). Git tags, drafts and prereleases are not removed.

- [Latest release](https://github.com/anime-db-project/anime-mapping-db/releases/latest)
- [Runtime database (zstd)](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db.zst)
- [Release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json)

```text
data/mappings/mappings.db
data/mappings/mappings-evidence.db
```

<a name="release-assets-and-consumption"></a>
<a name="section-15"></a>

## Release assets and consumption

Each published release includes runtime and evidence databases, zstd-compressed assets, portable resolver-safe text routes, a machine-readable manifest and SHA-256 checksums. Text exports contain directed, ambiguity-filtered results rather than raw graph edges.

The release manifest is authoritative for schema versions, generated size, dataset versions, hashes, counts and fingerprint. These values change with each build, so static totals in README should not be interpreted as live coverage. Validate checksums before loading remote assets.

The release workflow supports manual runs and explicit collection-triggered publication. Scheduled publishing can skip a release when input fingerprints are unchanged. GitHub already provides source-code archives, so the project does not ship redundant copies.

| File | Purpose |
| --- | --- |
| `mappings.db` | Compact, directly queryable runtime SQLite |
| `mappings.db.zst` | Compressed runtime database for applications |
| `mappings-evidence.db.zst` | Compressed evidence and provenance SQLite |
| `mappings.tsv.zst` | Portable filtered directed TSV routes |
| `mappings.jsonl.zst` | Portable filtered directed JSON Lines routes |
| `manifest.json` | Schema, sources, coverage, checksums and fingerprints |
| `SHA256SUMS` | SHA-256 integrity hashes |

```text
source_provider
source_id
target_provider
target_id
confidence
evidence_count
evidence_group_count
max_weight
origin
```

`source_provider` — Source provider; `source_id` — Source ID; `target_provider` — Target provider; `target_id` — Target ID; `confidence` — Confidence; `evidence_count` — Evidence record count; `evidence_group_count` — Independent evidence groups; `max_weight` — Strongest source weight; `origin` — Route provenance

<a name="validation-and-development"></a>
<a name="section-16"></a>

<details>
<summary><strong>Validation and development</strong></summary>

CI checks tests, formatting, database integrity, anchors and redirects, source confidence, conflict behavior, portable lookups and release packages. A successful build must produce non-empty accepted mappings without violating data and identity rules. Contributors should adjust importers and tests together.

```bash
python -m pip install -e .
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```

[Identity contract](docs/IDENTITY.md)

</details>

<a name="documentation"></a>
<a name="section-17"></a>

## Documentation

- [Identity and matching](docs/IDENTITY.md)
- [Data licensing](DATA_LICENSE.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)
- [anime-db-bot](https://github.com/anime-db-project/anime-db-bot) · [anime-timestamp-db](https://github.com/anime-db-project/anime-timestamp-db)

<a name="license-and-attribution"></a>
<a name="section-18"></a>

## License and attribution

Code: Apache-2.0. Compiled databases contain third-party data with separate terms, including ODbL/DbCL and attribution obligations. Consult both license documents before redistribution. [Apache-2.0](LICENSE) · [DATA_LICENSE.md](DATA_LICENSE.md) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

YummyAnime catalogue titles are supplemented by up to 100 detail lookups per collection (`MAPPINGS_YUMMYANI_DETAIL_LIMIT`), within the existing request budget. Only original and alternate names are retained; checkpoints preserve successful names for unchanged IDs/slugs and refresh after 30 days.

<a name="complete-identifier-inventory"></a>
<a name="section-19"></a>

<details>
<summary><strong>Complete identifier inventory</strong></summary>

The runtime database exposes `identifier_registry` and `identifier_status` (mapped, conflicting, ambiguous alias, scoped reference, or unmatched). `title_catalogue_ids` records source membership even for unlinked native IDs. Kinopoisk, World Art, Kodik and other scoped identifiers are independently searchable without treating a shared series or translation as title equivalence. Names, catalogue IDs, statuses, aliases, labels and references are stored in SQLite; no separate export files are produced. Ten previously unavailable web sources are disabled by default; enable only after verifying permitted access. No playback data is collected.

</details>

<a name="additional-direct-title-catalogues"></a>
<a name="section-20"></a>

<details>
<summary><strong>Additional direct title catalogues</strong></summary>

Bangumi (official weekly Archive, anime subjects only), AnimeThemes (API anime names, synonyms and external resources), Hikka (catalogue with Ukrainian titles and rotating detail enrichment), SIMKL (known anime IDs, rotating detail enrichment), TMDB movie and TV (separate namespaces, known anime-associated IDs, rotating detail enrichment). Direct bulk collection and distribution require the corresponding `MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1` repository variable. SIMKL requires `MAPPINGS_SIMKL_CLIENT_ID`; TMDB requires `MAPPINGS_TMDB_ACCESS_TOKEN` as secrets. TMDB and SIMKL are seeded enrichment, not complete independent catalogue discovery. Names and ID references are stored only in the existing SQLite database.

TMDB movie and TV collectors are disabled by default; set `MAPPINGS_ENABLE_TMDB_MOVIE_TITLES=1` and/or `MAPPINGS_ENABLE_TMDB_TV_TITLES=1` only when the API token and permission are available. Existing TMDB mappings from other sources are unaffected.

Release storage `compact-v16` dictionary-encodes language tags, repeated title strings, source names, combined title kind/source/field claims, relationship scopes, catalogue identifiers and repeated sets of catalogue sources, edge metrics and name provenance sets. The identity dictionary is shared by graph and catalogue data; `nodes` is a compatibility view over graph membership. Graph node numbers remain unchanged, including those referenced by paired evidence. Namespaces use integer dictionary keys; exactly round-trippable decimal IDs use integer storage, with original strings exposed by indexed compatibility views. Other IDs, including leading-zero strings, remain text. The URL reverse index stores only literal paths; embedded IDs use the existing packed primary key. Scope claims use shared dictionaries and normalized title text is omitted only when SQLite lowercase reconstructs the exact original normalized string; other Unicode normalization results remain explicitly stored. Homogeneous standard conflict reasons are exposed through a virtual generated column; mixed reasons retain ordinary text storage. Original read-only SQL views retain the logical schema and source provenance. SQLite assets use Zstandard level 15 with a 32 MiB long-distance window and two worker threads; text exports retain level 9. The writable build database remains separate; no additional release assets are created.

</details>

<a name="reuse-read-connections-for-batches"></a>
<a name="section-21"></a>

<details>
<summary><strong>Reuse read connections for batches</strong></summary>

The default resolvers continue to open and close read-only SQLite connections for each call. For repeated lookups in a single synchronous thread, opt in to a bounded session:

```python
from pathlib import Path
from anime_mapping_db import MappingResolver, TitleNameResolver, AnchorResolver

path = Path("mappings.db")
with MappingResolver(path).session() as resolver:
    mappings = [resolver.resolve({"mal": value}) for value in ("1", "5114")]

with TitleNameResolver(path).session() as resolver:
    results = [resolver.search(name) for name in ("Naruto", "Cowboy Bebop")]

with AnchorResolver(path).session() as resolver:
    members = resolver.ids_for("amdb:1")
```

Optional distribution profiles can be generated from the matching full runtime and decompressed compact evidence release:

    python -m anime_mapping_db package-profiles --runtime mappings.db --evidence mappings-evidence.db --output profiles

Core retains the direct ID resolver, anchors, ambiguity and aliases, not title names or URL/catalogue metadata. Since compact-v7 the canonical evidence asset is already paired with Full, so this command creates Core only (legacy releases can still generate an Evidence Graph). Omitted logical catalogue/metadata rows are checked before packaging. These are locally generated optional profiles, not additional default release assets.

Evidence record keys use lossless decimal templates when a literal pattern repeats frequently. Arbitrary keys are preserved as text; the SQL view `records` returns the exact original key, source, weight and record ID. Evidence membership stores the first two sorted nodes in the existing packed record row and excess nodes separately, with the original record_nodes and edge_evidence projections. The paired evidence layout and runtime checksum contract are unchanged. Use the current builder for efficient replay of packed membership; its temporary lookup tables are never published. Use the compact-v11 or newer builder when retaining datasets from this release: earlier builders checked for a physical records table and cannot import the new view.

</details>

<a name="modular-sqlite-and-portable-exports"></a>
<a name="section-22"></a>

<details>
<summary><strong>Modular SQLite and portable exports</strong></summary>

Release builds include compressed Core, Registry, Names, URLs, Catalogues, Provenance and Works modules. Full and Core remain standalone; the metadata categories share the exact Registry file. Registry stores the complete identity dictionary, source registry, current AMDB membership and anchor history. Catalogue-only IDs are retained even when their AMDB anchor is absent. Integer dictionary keys are release-local; only public anchor IDs and provider/external ID pairs are portable between generations.

After decompression, use the matching registry:

    from pathlib import Path
    from anime_mapping_db.storage.modules import open_module

    with open_module(Path("mappings-names.db"), Path("mappings-registry.db")) as db:
        rows = db.execute(
            "SELECT n.* FROM title_names n JOIN amdb_identities a "
            "USING(provider,external_id) WHERE a.anchor_id=?", (12345,)
        ).fetchall()

The category views are temporary, read-only SQL views across attached databases. SQLite cannot enforce foreign keys across files; packaging checks every cross-file reference and verifies exact logical rows, and opening verifies the Registry checksum and build ID. The registry does not turn scoped references or unmatched IDs into confirmed equivalence. Core preserves direct resolver semantics, which differ from anchor membership.

The Full runtime exposes identifier_provenance and source_registry. Source names identify the reporting/attributed dataset or a reported source label, not necessarily the original upstream owner, an explicit raw observation, or independent evidence. Derived graph promotions are marked separately in the evidence observation view. Existing title_catalogue_ids source sets are reused. The evidence audit connection exposes identifier_observations with source record keys, groups and weights; newly ingested single-namespace mapping records are preserved separately without creating edges. Older releases cannot recover observations they never recorded.

PostgreSQL and Parquet are opt-in exports from a verified paired release, not independent crawls. The Export PostgreSQL and Parquet workflow accepts a release tag, format and category. It creates verified downloadable workflow artifacts and can optionally attach new assets to that release without overwriting existing files. PostgreSQL uses a disposable isolated PostgreSQL 17 container and a custom pg_dump archive. Restore into an empty PostgreSQL database:

    pg_restore --no-owner --no-privileges -d anime_mapping_db mappings-all.pg.dump

Parquet is a tar archive of Zstandard-compressed logical tables under runtime/ and evidence/, with a manifest and license notices. Both formats preserve logical rows and original string IDs, not SQLite-specific packed DDL or resolver implementation. The exporter restores/reads all exported tables and verifies their row fingerprints. Install pyarrow==19.0.1 for Parquet; PostgreSQL requires Docker. All formats retain the upstream data licensing obligations.

</details>

<a name="reading-the-evidence-database"></a>
<a name="section-23"></a>

<details>
<summary><strong>Reading the evidence database</strong></summary>

Use the matching runtime from the same release; the compressed evidence filename has not changed. SQLite does not allow persistent views across attached databases, so the public read helper constructs temporary views in a validated, read-only connection:

    from pathlib import Path
    from anime_mapping_db import open_evidence

    with open_evidence(Path("mappings-evidence.db"), Path("mappings.db")) as db:
        rows = db.execute("SELECT * FROM edge_evidence WHERE record_id=?", (1,)).fetchall()

The helper checks the build generation, exact node numbering and runtime asset SHA-256. For intentional local runtime override edits, pass verify_asset=False; generation and node checks remain mandatory. Older standalone evidence releases remain readable. A mismatched runtime fails closed. Keep a single audit session open for repeated queries to amortize validation.

Anchor schema v2 preserves historical merge/split events (`AnchorResolver.lineage_for(anchor)`) and a high-water mark to prevent ID recycling. Legacy redirects are imported as historical merge events; splits are not equivalence redirects. A writer lock protects local overrides while rebuilding; a busy writer must be retried after the update. A shared build ID identifies matching runtime/evidence generations.

For batches, use `MappingResolver.resolve_many(identities)` to retain strict scalar semantics while reusing one connection. Read sessions use a configurable mmap window (`MAPPINGS_READ_MMAP_BYTES`, default 268435456; 0 disables it). Ordinary one-shot calls do not configure mmap. Close sessions before replacing the database.

Sessions reuse the SQLite page and statement caches in the current thread, close on normal or exceptional exit, and do not change the matching rules. Keep a session scoped to a batch; reopen it after atomically replacing a database file. Do not hold a session across asynchronous task boundaries.

</details>

<a name="collector-configuration"></a>
<a name="section-24"></a>

<details>
<summary><strong>Collector configuration</strong></summary>

Request budgets, per-second/minute/hour limits, randomized delays and 429 retry limits are in `anime_mapping_db/config/crawler_sources.json`. The collector implementation lives under `anime_mapping_db/collectors/`; source declarations are in `anime_mapping_db/config/sources.py`. Collection and packaging are in `anime_mapping_db/pipeline/`, storage helpers in `anime_mapping_db/storage/`, and audit/reporting in `anime_mapping_db/reporting/`.

The slowest successful collectors use moderately increased local pacing limits, without changing permission checks, request budgets or Retry-After handling. Provider limits and terms take precedence. Bahamut IDs are collected via the Wikidata SPARQL source (QLever, then WDQS); previous validated snapshots are retained if the endpoints fail. No bundled snapshot is used.

</details>

<a name="title-language-normalization"></a>
<a name="section-25"></a>

<details>
<summary><strong>Title language normalization</strong></summary>

Published title claims use base language codes (for example `ru`, `en`, `pt`) rather than separate regional buckets. Explicit scripts remain distinct (`ja-Latn`, `ja-Kana`, `zh-Hans`, `zh-Hant`); Mandarin and Cantonese remain separate. Known provider-specific aliases are normalized at import, including retained snapshots; ambiguous or non-language labels become `und`. Original name strings and dataset/source-field attribution are retained. Different translations are not deleted, and identical claims from different sources remain attributable. The source snapshots remain unchanged. The manifest tracks `storage.title_language_profile` independently of the physical storage profile to rebuild a release when normalization changes.

</details>

<a name="title-card-urls"></a>
<a name="section-26"></a>

<details>
<summary><strong>Title card URLs</strong></summary>

```python
from anime_mapping_db import URLResolver
resolver = URLResolver("mappings.db")
with resolver.session():
    url = resolver.url_for("mal", "40748")
    claims = resolver.urls("mal", "40748")   # URL, dataset, source field and basis
    origins = resolver.source_urls("mal")
    templates = resolver.templates("mal")
    ids = resolver.ids_from_url(url) if url else []
    # resolver.urls_for_amdb(anchor_id)
```

Links are supplied by source snapshots (including AOD URL arrays), verified
catalogue pages, explicit API fields and Wikidata P1630 formatters. No domain
or title path is generated from a provider name or an ID-only response.
The read-only SQL views `title_urls`, `source_urls`, `url_templates` expose
provenance, observed source origins and reusable patterns. Scheme/host and
path parts are dictionary-encoded with references to existing identity keys;
unusual URLs retain their exact path. Only proven links for a given ID are
returned, not speculative expansions for unobserved IDs. A source origin
does not assert that a homepage at its root was independently checked.
`basis=formatter` distinguishes a supplied URL formatter from an observed
link; neither implies live page availability or title equivalence.
Player/embed/API URLs, credentials, fragments and unapproved query parameters
are excluded. No additional requests to existing native providers are made.

</details>

<a name="curated-and-automatically-discovered-source-urls"></a>
<a name="section-27"></a>

<details>
<summary><strong>Curated and automatically discovered source URLs</strong></summary>

The small packaged registry
[`anime_mapping_db/config/source_urls.json`](anime_mapping_db/config/source_urls.json)
records reviewed public origins and title path templates independently of the
automatic collectors. A provider may have an origin but no safe title route.
Candidate origins are retained for review, not returned as public links.

The released `manual_source_urls` and `manual_url_templates` views retain the
curated evidence. `source_url_catalogue` and `url_template_catalogue` label
identical manual and automatic claims as `hybrid`. Existing `title_urls`
contains only observed or upstream formatter claims. Automatic inferred paths
are never blindly applied to unobserved IDs; e.g. a repeated title-specific slug
is not a universal template.

`URLResolver.urls(provider, id)` returns original claims;
`generated_urls(provider, id)` constructs a separately labelled fallback for a
known, unambiguous ID matching a curated template. `url_for` prefers original
claims and falls back to curated generation (disable it with
`allow_generated=False`). `urls_for_amdb(..., include_generated=True)` is an
explicit opt-in for AMDB-wide generated fallbacks. No generated link adds a
mapping edge, identity, or observed URL claim. The config hash is part of the
release URL profile, so manual edits invalidate the release fingerprint.

Source resources are stored independently of title URLs in `source_links` and `source_link_evidence`. A source may have multiple primary or additional websites, channels, API endpoints, documentation and other resources. `URLResolver.source_links(source, link_type=None, primary_only=False, language=None)` returns typed links with access type and manual/automatic/hybrid provenance; `source_link_evidence(source)` returns individual evidence claims. Publicly advertised invitations are curated manually, not taken from private sessions. Automatic claims use observed title origins and configured source endpoints, without additional network requests. These links do not establish ID equivalence.

**Works and independent matching.** The Works module (`mappings-works.db`, with Registry) stores source-native franchise memberships, title relationships, episode/season/material identifiers, entity names and official resources. A franchise key is scoped to its source (`franchise:<provider>:<id>`); membership does not merge AMDB titles. `WorkResolver.relations_for_amdb(anchor)` returns scoped relationships across accepted title IDs. `WorkResolver.franchises_for(provider, id)`, `franchise_members(key)`, `resources(provider, id)`, `names(provider, id)` and `unmatched(provider)` expose independent observations. `WorkResolver.formats(provider, id)` returns source-attributed format claims. `WorkResolver.candidates(provider, id)` returns exact shared-name candidates, excluding known contradictory formats; candidates are not confirmed mappings. Year and total episode count are used only in the collection/build matching inputs and are not published in the mapping databases or exports. Automatic graph promotion normally requires two consistent explicit references to one existing component. Anixart and AniZone are audited title-scope exceptions: two different exact normalized names, matching year/format/total episodes, and a unique conflict-free existing component containing at least two core catalogue IDs may attach a missing native title ID. It cannot merge existing components; derived evidence is revalidated on rebuild. `WorkResolver.sequence_candidates(provider, id)` ranks up to 100 name/format candidates using common, unconflicted mapped prequels or sequels and returns the original relation evidence. These are suggestions, not graph promotions; shared franchise membership alone is not identity evidence.

The new `amfr:` registry groups source-native franchises only when the observed membership consists of the same two or more confirmed AMDB titles, an explicit normalized franchise name agrees, and no competing franchise from the same source or mapping conflict exists. Native seed IDs remain aliases; `WorkResolver.franchise_group(key)`, `group_franchises(id)` and `group_members(id)` resolve the group. AniLiberty franchise collection is optional: set `MAPPINGS_ENABLE_ANILIBERTY_FRANCHISES_TITLES=1` and `MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED=1` only after authorization; the separate collector validates robots.txt and stops on denial.

</details>

<a name="scoped-amdb-associations-and-conservative-graph-enrichment"></a>
<a name="section-28"></a>

<details>
<summary><strong>Scoped AMDB associations and conservative graph enrichment</strong></summary>

`ScopedLinkResolver(db).anchors_for(provider, id)` and
`references_for(amdb_id)` expose explicit related title IDs, source lineages,
scope and candidate cardinality without claiming equivalence. A result can be
`single_source`, `corroborated` or `ambiguous`; the latter is preserved in
both lookup directions. The `identity_member` flag distinguishes graph members.
`resolve-json` exposes the same separate fields, including possible typed TMDB
matches. Numeric equality of TMDB movie and TV IDs is never sufficient to
assign a type. `MappingResolver.resolve_alias(namespace, id)` is an opt-in
lookup for an unambiguous canonical alias; normal direct lookup is unchanged.

Existing Wikidata bulk snapshots retain explicit external ID claims alongside
the QID. New Kinopoisk/IMDb movie IDs can enter the graph only if the same QID
has a matching TMDB movie and at least two existing core IDs in one group,
another native source corroborates the exact pair, and all candidate and graph
routes are globally unambiguous. Existing nodes and AMDB partitions are never
reassigned by this enrichment. A failed partition comparison aborts the build.

Shikimori's existing permission-gated GraphQL collector requests explicit
World-Art and Kinopoisk card links with the other ID/name fields. World-Art
promotion requires the exact animation card from Shikimori and corroboration
by a Kodik material referencing the same group, without conflicting IDs.
Legacy snapshots without these fields retain scoped references only. Repeated
translations are not independent evidence. Existing source quotas and
authorization rules are unchanged. No new crawler or paid API is required.

</details>

**Explicit robots.txt permission.** After the site operator has authorized automated collection of the metadata routes used by a source, set repository Variable `MAPPINGS_<SOURCE>_ROBOTS_PERMISSION_CONFIRMED=1`. Each collector has a fixed same-origin HTTPS metadata route allowlist in `anime_mapping_db/config/robots_permissions.py`; no manual path lists are needed. Unset or any value other than 1 grants nothing. Existing title collection/redistribution and AnimeVost detail permission gates remain required. HTTP denials, authentication, rate limits, redirects and unverifiable robots documents remain enforced. The previous `*_ROBOTS_ALLOWED_PATHS` variables are no longer used; do not activate the new flag without permission covering the implemented routes. Changing the flag schedules a fresh attempt.

AniList metadata collection uses batches of up to 50 verified IDs from the preceding mapping release, via the documented GraphQL `id_in` filter, rather than deep catalogue pages. AniList and aniSearch retain verified incremental progress on transient failures as `partial`; this is not a full provider catalogue or a successful complete run.
