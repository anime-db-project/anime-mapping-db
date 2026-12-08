> **Projet développé avec l’aide de l’IA.**

<p align="center">
  <a href="../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <strong>Français</strong> · <a href="README.it.md">Italiano</a>
</p>

# anime-mapping-db

[![CI](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml)
[![Releases](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/release.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/releases)
[![Python](https://img.shields.io/badge/Python-3.11--3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license](https://img.shields.io/badge/Code-Apache%202.0-D22128.svg)](../LICENSE)
[![Data license](https://img.shields.io/badge/Data-Upstream%20terms-555555.svg)](../DATA_LICENSE.md)

Catalogue SQLite réutilisable des identifiants d’anime entre services. Il conserve les identités AMDB stables, les sources, les noms alternatifs et les ambiguïtés sans fusion abusive.

Dans les nouvelles versions, un espace de noms correspond à une source. `source_namespaces` recense les sources et `source_identifier_types` distingue le type d’entité et d’identifiant (`id`, `slug`, etc.). `typed_identifier_registry` et `typed_identifier_aliases` permettent des requêtes typées. Les anciennes clés du graphe et requêtes restent compatibles ; les valeurs ambiguës ne sont pas résolues automatiquement.

<a name="database-overview"></a>

<!-- BEGIN AUTO-GENERATED DATABASE STATS -->
## La base en chiffres

Cette version contient **35,201 groupes d'identités AMDB indexés**. Il s'agit d'une mesure de la base, **pas du nombre vérifié de titres d'anime distincts**.

| Indicateur | Valeur |
| --- | ---: |
| Groupes d'identités AMDB indexés | **35,201** |
| Espaces d'ID fournisseurs | **73** |
| Jeux sources | **58** |
| Liens acceptés | **1,357,394** |
| Routes dirigées sûres | **2,644,980** |
| Correspondances directionnelles ambiguës | **23,345** |
| Enregistrements sources | **928,258** |
| Relations de preuves | **2,482,509** |
| Taille SQLite | **210.2 MiB** |
| SQLite compressée | **54.7 MiB** |

<a name="database-ambiguity"></a>

<details>
<summary>Correspondances ambiguës et différences de portée</summary>

Une route ambiguë signifie qu'un ID source possède plusieurs candidats acceptés dans un espace cible, et non nécessairement que des œuvres distinctes sont associées par erreur. Les découpages différents des séries et saisons, les saisons divisées, les épisodes spéciaux, les plages d'épisodes et les compilations sont des causes fréquentes. Des données sources obsolètes ou contradictoires sont aussi possibles. La sélection automatique reste bloquée et les preuves originales sont conservées.

ID externes concernés: **12,396**. Clés (fournisseur, ID) en double: **0**. Le nombre d'erreurs de correspondance confirmées n'a pas été établi.

### Différences de périmètre documentées

| Indicateur | Valeur |
| --- | ---: |
| Série / saisons différentes | **7,872** |
| Parties d'une même saison | **211** |
| Épisodes spéciaux / autres groupes | **716** |
| Plages d'épisodes disjointes | **104** |
| Plages d'épisodes de film disjointes | **0** |
| Preuves présentes, cause non établie | **7,017** |
| Aucune preuve de périmètre prise en charge | **7,425** |

Une catégorie précise exige des preuves explicites pour tous les candidats dans un même jeu de données. Elle décrit la structure de la correspondance, pas son exactitude vérifiée indépendamment.

</details>

<a name="database-performance"></a>

<details>
<summary>Performance des recherches locales</summary>

| Indicateur | Par requête | Session ouverte |
| --- | ---: | ---: |
| Médiane | **1.210 ms** | **0.051 ms** |
| Moyenne | **1.216 ms** | **0.055 ms** |
| p95 | **1.263 ms** | **0.085 ms** |
| p99 | **1.316 ms** | **0.110 ms** |
| Requêtes séquentielles/s | **822** | **18,232** |

Ouverture et préchauffage exclus ; résultats identiques vérifiés.

| Opération — Médiane (ms) | Par requête | Session ouverte |
| --- | ---: | ---: |
| Titres | **1.104 ms** | **0.033 ms** |
| Recherche de titres | **1.042 ms** | **0.031 ms** |
| Recherche par langue | **1.056 ms** | **0.035 ms** |
| Groupe AMDB | **1.069 ms** | **0.034 ms** |

Appels séquentiels MappingResolver sur SQLite publiée avec cache chaud, Linux / Python 3.12 / SQLite 3.46.1. 300 IDs × 2 tours ; pas de latence réseau/API.

Les résultats dépendent du matériel (CPU, RAM et stockage), du système d’exploitation, des versions de SQLite/Python, de l’état du cache et de la charge concurrente. Ces mesures décrivent l’environnement de test, sans garantir les performances.

</details>

Instantané de version: **2026-12-08**, [v2026.12.08.70](https://github.com/anime-db-project/anime-mapping-db/releases/tag/v2026.12.08.70). [Manifeste actuel](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json).

<!-- END AUTO-GENERATED DATABASE STATS -->

<a id="start-here"></a>

**Pour commencer.** Téléchargez la [SQLite publiée](https://github.com/anime-db-project/anime-mapping-db/releases/latest) et utilisez le resolver, SQL ou les exportations TSV/JSONL compressées. Deux ID de fournisseurs ne désignent pas toujours le même périmètre d’épisodes.

<a id="contents"></a>

<details>
<summary><strong>Sommaire et navigation</strong></summary>

Les indicateurs principaux restent visibles ; dépliez uniquement les sections utiles.

- [Statistiques des bases](#database-overview)
- [Accès rapide](#start-here)
- **Prise en main**
  - [Fonctionnalités](#section-01)
  - [Identité et règles de rapprochement](#section-02)
  - [Sources de données](#section-03)
  - [Collecte indépendante des titres et alias](#section-04)
  - [Sources et provenance](#section-05)
  - [Structure des bases](#section-06)
  - [Démarrage rapide](#section-07)
- **Données et exploitation**
  - [Utilisation du résolveur](#section-08)
  - [Comment utiliser la base de données](#section-09)
  - [Confiance et conflits](#section-10)
  - [Bases de données et versions](#section-11)
  - [Fichiers de publication et intégration](#section-12)
  - [Validation et développement](#section-13)
  - [Documentation](#section-14)
  - [Licence et attribution](#section-15)

</details>

**Guides et documentation technique.** Les guides essentiels sont visibles ; les grandes références sont dépliables.

<a name="fonctionnalités"></a>
<a name="section-01"></a>

## Fonctionnalités

- Identifiants `amdb:<anchor_id>` stables entre les reconstructions.
- Correspondances justifiées par des preuves, une confiance et une gestion des conflits.
- Résolution directe sans parcours arbitraire du graphe.
- Séparation des bases légères d'exécution et des preuves détaillées.
- Versions GitHub avec bases compressées, exports textuels, manifestes et sommes de contrôle.

<a name="identité-et-règles-de-rapprochement"></a>
<a name="section-02"></a>

## Identité et règles de rapprochement

Anime Mapping DB fournit une identité stable propre au projet, `amdb:<anchor_id>`, sans dépendre de MAL, AniList ou d'une autre plateforme. Elle peut être conservée entre builds. `entity_id`, en revanche, n'est qu'une clé SQLite interne d'une compilation donnée.

Les identifiants externes sont des nœuds `(provider, external_id)`. Des nœuds confirmés peuvent appartenir à une même œuvre, mais deux IDs différents du même fournisseur ne sont jamais fusionnés en une seule entité. Les cas ambigus restent indéterminés.

Une reconstruction préserve les anchors des œuvres conservées ou enrichies. Les fusions légitimes produisent des redirections et les scissions de nouveaux IDs, sans réutiliser d'anciens numéros pour des œuvres sans rapport. Les bases associées conservent ainsi leurs références.

```text
(provider, external_id) ──accepted edge── (provider, external_id)
          \                         /
           \── stable amdb:<anchor_id> ──/
                   │
              anchor redirects
```

<a name="sources-de-données"></a>
<a name="section-03"></a>

<details>
<summary><strong>Sources de données</strong></summary>



</details>

<a name="collecte-indépendante-des-titres-et-alias"></a>
<a name="section-04"></a>

<details>
<summary><strong>Collecte indépendante des titres et alias</strong></summary>

Nouveaux collecteurs de métadonnées : An1me, AnimeZone, FrixySubs, AnimeXin, Anoboye, DonghuaStream, Lucifer Donghua, FRAnime, AnimeAV1, Latanime, MonosChinos, AnimeONE (distinct d’AnimeOn) et Proxer. La collecte et la redistribution exigent `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1` ; Proxer requiert le secret `MAPPINGS_PROXER_API_KEY`. Animeyard et Voiranime sont facultatifs. AniZone utilise la pagination publique Livewire vérifiée pour les ID et les titres. Tsukuyomi prend en charge les ID natifs, slugs et références MAL explicites, mais reste désactivé par défaut car robots.txt interdit /api/. Uniquement avec autorisation explicite de l’API browse et de la redistribution, régler les deux variables sur 1. L’exception ne couvre que browse ; les restrictions spécifiques et refus HTTP restent appliqués. Les collecteurs Telegram des sujets OnWave et des noms de fichiers Dublyazhnaya sont désactivés par défaut et nécessitent autorisation et authentification explicites. Aucun média ni donnée de participant n’est collecté. La configuration détaillée figure dans la version anglaise.

**La collecte Proxer est suspendue pour une durée indéterminée**, en attendant la nouvelle API et une autorisation confirmée. Le collecteur, les identifiants, les liens et les instantanés validés sont conservés ; les clés et variables ne lèvent pas la suspension.

Le [catalogue Dublyazhnaya](https://dublyajnaya.studio/) fournit les titres russes des anime et donghua et les identifiants Kinopoisk dans un JSON public. Aucun identifiant propre au studio ; dramas et émissions exclus. Autorisation de collecte et redistribution : `MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED=1` ; option : `MAPPINGS_ENABLE_DUBLYAZHNAYA_TITLES`.

- [AnimeOn](https://api.animeon.cloud/api/anime) — API native ; identifiants, titres et alias.
- [AllAnime](https://api.allanime.day/api) — GraphQL, API native ; identifiants, titres et alias.
- [MyAnimeList](https://myanimelist.net/apiconfig/references/api/v2) — REST, API native ; identifiants, titres et alias.
- [Shikimori](https://shikimori.io/api/graphql) — GraphQL, API native ; identifiants, titres et alias.
- [Kitsu](https://kitsu.io/api/edge/anime) — JSON:API, API native ; identifiants, titres et alias.
- [AniList](https://docs.anilist.co/guide/terms-of-use) — GraphQL, API native ; identifiants, titres et alias.
- [soruly/anilist-chinese](https://github.com/soruly/anilist-chinese) — Titres et synonymes chinois par ID AniList (JSON, sans nouvelles arêtes).
- [AnimeGo](https://animego.me/anime) — Fiches publiques : ID numérique, slug, titres, alias, URL et références explicites. Pas de promotion dans le graphe avant vérification en direct.
- OnWave — Catalogue public, identifiants natifs, titres et références explicites à Shikimori. Liste complète, jusqu’à 800 détails par jour ; références seulement avant vérification.
- AnimeVost — Sitemap public, identifiants numériques et slugs. Détails avec autorisation séparée ; arrêt en cas de refus. Aucun titre déduit du slug.
- [Anixart](https://anixart-app.com) — Fiches publiques, identifiants numériques, titres et alias. Indiquez les ID connus et autorisés dans `MAPPINGS_ANIXART_RELEASE_IDS` (séparés par des virgules), et confirmez les droits de collecte et de redistribution avec `MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED=1`. Jusqu’à 100 fiches par jour ; ni index complet ni API mobile. Rattachement à un groupe existant unique avec deux noms normalisés exacts et la même année, le même format et le même nombre total d’épisodes.
- BS.to — Identifiants de série et de saison séparés ; genre Anime explicite. Aucun hôte de secours ; collecte réelle non vérifiée.

**Périmètre des données.** La base de correspondances conserve les identifiants, les titres, les formats (TV, Movie, OVA, etc.) attribués aux sources, les liens et les relations. L’année de sortie et le nombre total d’épisodes servent uniquement à la collecte et au rapprochement interne ; ils ne sont pas publiés dans SQLite, les modules ou les exports. `WorkResolver.formats(provider, id)` fournit les formats par source ; `WorkResolver.candidates(provider, id)` propose des rapprochements de noms, pas des correspondances confirmées. `WorkResolver.sequence_candidates(provider, id)` classe jusqu’à 100 candidats selon les titres, les formats et les préquelles ou suites communes sans conflit, avec les preuves d’origine. Les correspondances AMDB ne sont pas modifiées.


Confirmez les droits de collecte et de redistribution de chaque source ; les détails AnimeVost nécessitent une autorisation supplémentaire. `MAPPINGS_ONWAVE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_BSTO_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED=1`.

**L’inférence conserve les labels d’origine : title_name_language_claims expose source_language et language_basis. Les langues incertaines restent und.**

Autorisations : `MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEGO_TITLES_PERMISSION_CONFIRMED=1` (uniquement avec les autorisations nécessaires).
- [AniDB](https://anidb.net/api/anime-titles.xml.gz) — export officiel des titres.
- [AniSearch](https://api.anisearch.com) — identifiants connus uniquement, par étapes.
- [IMDb](https://developer.imdb.com/non-commercial-datasets/) — `title.basics.tsv.gz`, `title.akas.tsv.gz`: exports officiels des titres limités aux identifiants IMDb d’animes connus.
- [Kodik](https://kodik-api.com/list) — `/list`, `/translations/v2` (material ID, translation ID, title, type).

La collecte massive et la publication nécessitent une autorisation (`MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1`). MAL nécessite le secret `MAPPINGS_MAL_CLIENT_ID`. AniList interdit la collecte massive sans permission. Les nouveaux adaptateurs sont testés unitairement ; aucune collecte complète en direct n’a encore été validée. `title_names`, `title_catalogue_ids`, `title_catalogue_references`, `title_languages` et `title_source_languages` conservent les titres, identifiants, alias et la couverture linguistique indépendamment de anime-db. La collecte et les publications sont lancées manuellement.


Le constructeur regroupe des entrées configurées, entre jeux de données directs et catalogues complémentaires vérifiés. Ces compléments ne peuvent pas créer une identité sans confirmation indépendante. Entrées et licences figurent dans le manifeste.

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
- [nattadasu/animeApi](https://github.com/nattadasu/animeApi)
- [anilifecommunity/media-index](https://github.com/anilifecommunity/media-index) — uniquement les ID Bangumi, Kitsu et Simkl manquants, avec deux anchors sans conflit ; TVDB/TMDB sont exclus. Les conditions des données sources restent applicables.
- [AniLiberty API](https://api.anilibria.app/api/docs/v1/) — ID numériques des sorties avec références explicites à MAL/Shikimori ; correspondances ambiguës exclues.
- [notwindstone/MALToAnything](https://github.com/notwindstone/MALToAnything) — ID historiques SovetRomantica avec références explicites à Shikimori.
- [MALSync](https://github.com/MALSync/MALSync) — correspondances MAL explicites des saisons Crunchyroll et Netflix, sans décalage d’épisodes. La collecte quotidienne audite tous les adaptateurs anime dans `malsync-inventory`, sans utiliser les attentes des tests comme preuves.
- [Anime365](https://github.com/ragedrugg/anime365) — ID numériques de séries avec références MAL explicites.
- [Docchi](https://docchi.pl/) / [AnimeLib](https://animelib.org/) / ADKami — ID Docchi et AnimeLib ; ADKami optionnel via `MAPPINGS_ADKAMI_SNAPSHOT_URL`.
- [YummyAnime / Yani](https://api.yani.tv/swagger) — collecteur optionnel, configuré par défaut ; autorisation et jeton requis (`MAPPINGS_ENABLE_YUMMYANI=1`, `MAPPINGS_YUMMYANI_APPLICATION_TOKEN`). Les collectes et publications planifiées sont suspendues pendant l'extension MALSync ; les lancements manuels restent disponibles. `MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED=1`.
- [Annict](https://annict.com/en/terms/api) — Catalogue Annict — références MAL explicites, intervalle de 168 heures. Secret `MAPPINGS_ANNICT_ACCESS_TOKEN` et autorisation `MAPPINGS_ANNICT_PERMISSION_CONFIRMED=1` requis.
- [animap.id](https://animap.id/docs/map) — export d'identifiants en une requête toutes les 48 heures ; uniquement les ID manquants avec deux ancres confirmées.
- [athanasso/anime-offline-database](https://github.com/athanasso/anime-offline-database) — export hebdomadaire ODbL-1.0 ; correspondances dérivées, sans vote indépendant.
- [rensetsu/db.rensetsu.public-dump (SilverYasha)](https://github.com/rensetsu/db.rensetsu.public-dump)

`amdb:<anchor_id>` est l'identifiant stable d'un titre. Les IDs externes sont des alias justifiés; `entity_id` est propre à une compilation. Les relations ambiguës ne sont pas choisies automatiquement. [Identity contract](../docs/IDENTITY.md).

</details>

<a name="sources-et-provenance"></a>
<a name="section-05"></a>

<details>
<summary><strong>Sources et provenance</strong></summary>

Le constructeur télécharge des jeux de données publics et consigne les observations et leur provenance avant de former le graphe d'exécution. Les enregistrements dérivés d'une même source sont groupés afin de ne pas multiplier artificiellement les preuves.

Les sources directes peuvent établir des liens. AnimeAPI, AnimeAggregations, références AnimeThemes et Wikidata multi-ID n'enrichissent que des entités déjà prouvées par au moins deux anchors existants et compatibles. Cela évite de confondre adaptation, saison et franchise.

Adresses, empreintes et versions sont enregistrées dans le manifeste ; `anime_mapping_db/config.py` décrit les entrées. Les consommateurs n'ont pas besoin d'une API REST externe, seulement de SQLite.

```text
1. Télécharger les sources publiques
2. Regrouper les preuves par origine
3. Évaluer les correspondances directes
4. Résoudre les conflits et attribuer des IDs stables
5. Auditer, compacter et publier
```

</details>

<a name="structure-des-bases"></a>
<a name="section-06"></a>

<details>
<summary><strong>Structure des bases</strong></summary>

La base légère `mappings.db` contient nœuds, liens, conflits directionnels, entités stables, redirections et corrections manuelles. Elle vise les recherches directes indexées et non les parcours récursifs arbitraires.

La base séparée `mappings-evidence.db` conserve jeux d'entrée, observations, groupes de preuves et relations d'origine. Elle est facultative pour une simple application de correspondance d'IDs. Les deux fichiers sont contrôlés avant publication.

```text
mappings.db
  metadata · nodes · edges · conflicts
  entities · entity_nodes · anchor_redirects
  mapping_overrides · mapping_override_history

mappings-evidence.db
  metadata · datasets · nodes · evidence_groups
  records · record_nodes · edge_evidence (view)
```

</details>

<a name="démarrage-rapide"></a>
<a name="section-07"></a>

## Démarrage rapide

Python 3.11+:

```bash
git clone https://github.com/anime-db-project/anime-mapping-db.git
cd anime-mapping-db
python -m pip install -e .
python -m anime_mapping_db build --force
python -m anime_mapping_db status
```

<a name="utilisation-du-résolveur"></a>
<a name="section-08"></a>

## Utilisation du résolveur

Une recherche part d'un espace de noms et d'un ID externe pour ne retourner que des relations directes, acceptées et non ambiguës. Deux valeurs numériques identiques chez MAL et AniList ne suffisent pas.

Le résolveur Python ou SQLite peuvent être utilisés. Les tables d'entités et d'anchors portent les identifiants stables ; une traversée récursive non contrainte n'est pas équivalente à une résolution sûre.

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

<a name="comment-utiliser-la-base-de-données"></a>
<a name="section-09"></a>

## Comment utiliser la base de données

Les fichiers distribués permettent des consultations locales sans reconstruire la base ni obtenir de clé API. Plusieurs modes d'utilisation sont possibles :

- **Intégration Python.** Utiliser `MappingResolver` dans un bot, un site ou un catalogue.
- **SQLite directement.** Interroger la base hors ligne depuis Python, Rust, Go, Node.js, etc.
- **Analytique et import.** Charger TSV/JSONL dans d'autres bases, moteurs de recherche ou ETL.
- **Identifiant commun.** Enregistrer `amdb:<anchor_id>` pour relier plusieurs projets.
- **Vérification des sources.** Examiner la base de preuves pour comprendre les correspondances incertaines.

Téléchargez la base SQLite publiée sans la compiler :

```bash
curl -fL -o mappings.db \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db
```

Installez le paquet du dépôt (`python -m pip install -e .`) puis utilisez `MappingResolver` :

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("mappings.db")
if resolver.available:
    matches = resolver.resolve({"mal": "1"})
    print(matches)  # Verified, direct and conflict-safe provider IDs
```

Exemple de récupération des IDs AMDB et fournisseurs avec `sqlite3` de Python :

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

Ce SQL affiche les **membres de l'entité AMDB**, et non les routes directes strictement filtrées. Utilisez `MappingResolver.resolve()` pour ces dernières et conservez `anchor_id`, jamais `entity_id`.

Les exports TSV/JSONL peuvent être décompressés avec `zstd` ; leur format est détaillé dans les publications.

```bash
curl -fL -o mappings.tsv.zst \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.tsv.zst
zstd -dc mappings.tsv.zst | head -n 5
```

Pour joindre Timestamp DB, sélectionner des versions compatibles et vérifier manifestes et SHA-256.

<a name="confiance-et-conflits"></a>
<a name="section-10"></a>

<details>
<summary><strong>Confiance et conflits</strong></summary>

La confiance combine le poids de la meilleure source, les groupes de preuves indépendants et la corroboration. Une source forte ou deux groupes indépendants peuvent faire accepter une arête. Les preuves insuffisantes restent candidates.

Les conflits sont directionnels : `A → B` peut être ambigu même si l'inverse est sûr. Les exceptions manuelles acceptent ou rejettent un lien avec historique. Leur impact sur les autres applications doit être examiné.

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

<a name="bases-de-données-et-versions"></a>
<a name="section-11"></a>

## Bases de données et versions

Pour les intégrations, récupérer `mappings.db.zst` et `manifest.json` dans la dernière version. `mappings-evidence.db.zst` conserve les preuves ; `mappings.tsv.zst` et `mappings.jsonl.zst` sont des exports portables. Les publications planifiées dépendent des changements des sources.

- [Latest release](https://github.com/anime-db-project/anime-mapping-db/releases/latest)
- [Runtime database (zstd)](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db.zst)
- [Release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json)

```text
data/mappings/mappings.db
data/mappings/mappings-evidence.db
```

<a name="fichiers-de-publication-et-intégration"></a>
<a name="section-12"></a>

## Fichiers de publication et intégration

Les publications contiennent SQLite runtime et evidence, fichiers zstd, exports dirigés portables, manifeste et SHA-256. Les formats texte donnent les routes sûres après filtrage des ambiguïtés, et non les arêtes brutes.

`manifest.json` fait autorité pour les schémas, tailles, versions des sources, hashes, volumes et fingerprints. Ces chiffres changent entre builds ; vérifiez les empreintes des téléchargements plutôt que les valeurs figées d'un README.

Les publications répondent aux changements du projet, contrôles planifiés, tags et exécutions manuelles. Un contrôle sans nouvelle source peut ne rien publier. Les archives de code source sont fournies par GitHub.

| Fichier | Rôle |
| --- | --- |
| `mappings.db` | SQLite runtime compacte |
| `mappings.db.zst` | Base runtime compressée |
| `mappings-evidence.db.zst` | Base de preuves compressée |
| `mappings.tsv.zst` | Routes TSV dirigées |
| `mappings.jsonl.zst` | Routes JSON Lines dirigées |
| `manifest.json` | Schémas, sources, chiffres et empreintes |
| `SHA256SUMS` | Contrôles SHA-256 |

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

`source_provider` — Fournisseur source; `source_id` — ID source; `target_provider` — Fournisseur cible; `target_id` — ID cible; `confidence` — Confiance; `evidence_count` — Nombre de preuves; `evidence_group_count` — Groupes indépendants; `max_weight` — Poids maximal; `origin` — Origine

<a name="validation-et-développement"></a>
<a name="section-13"></a>

<details>
<summary><strong>Validation et développement</strong></summary>

La CI teste le formatage, l'intégrité SQLite, les anchors, redirections, conflits, niveaux de confiance et fichiers distribués. Les nouveaux importeurs doivent être accompagnés de tests.

```bash
python -m pip install -e .
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```

[Contrat d'identité](../docs/IDENTITY.md)

</details>

<a name="documentation"></a>
<a name="section-14"></a>

## Documentation

- [Identity and matching](../docs/IDENTITY.md)
- [Data licensing](../DATA_LICENSE.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
- [anime-db-bot](https://github.com/anime-db-project/anime-db-bot) · [anime-timestamp-db](https://github.com/anime-db-project/anime-timestamp-db)

<a name="licence-et-attribution"></a>
<a name="section-15"></a>

## Licence et attribution

Code sous Apache-2.0. Les données compilées conservent les conditions tierces, notamment ODbL/DbCL et les obligations d'attribution. Lire les deux documents avant redistribution. [Apache-2.0](../LICENSE) · [DATA_LICENSE.md](../DATA_LICENSE.md) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Les ressources des sources sont conservées séparément des URL de titres dans `source_links` et `source_link_evidence`. Plusieurs sites, canaux et API principaux ou complémentaires sont possibles. `URLResolver.source_links(source, link_type=None, primary_only=False, language=None)` fournit le type, l’accès et la provenance ; `source_link_evidence(source)` fournit les preuves. Les invitations publiées sont vérifiées manuellement. Les données automatiques proviennent des domaines observés et des points d’accès configurés, sans requêtes supplémentaires ni équivalence d’identifiants.

**Franchises et données indépendantes.** Works (`mappings-works.db` avec Registry) conserve les franchises propres à chaque source, les relations entre titres, les identifiants des épisodes, saisons et matériaux, les noms et ressources officielles. Une clé `franchise:<provider>:<id>` ne fusionne pas les titres AMDB. `WorkResolver.relations_for_amdb(anchor)`, `franchises_for(provider, id)`, `franchise_members(key)`, `resources(provider, id)`, `names(provider, id)` et `unmatched(provider)` permettent de les consulter. Les correspondances de noms et métadonnées restent des candidats ; une association automatique exige deux références explicites cohérentes au même groupe AMDB existant.

Le registre `amfr:` regroupe les franchises uniquement si elles possèdent les mêmes deux titres AMDB confirmés ou davantage et un nom explicite commun, sans conflit ni franchise concurrente de la même source. Les clés natives restent des alias. La collecte des franchises AniLiberty est facultative : `MAPPINGS_ENABLE_ANILIBERTY_FRANCHISES_TITLES=1` et `MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED=1` après autorisation.

**Autorisation explicite robots.txt.** Uniquement avec l’accord de l’exploitant pour les chemins de métadonnées définis dans le code : `MAPPINGS_<SOURCE>_ROBOTS_PERMISSION_CONFIRMED=1`. Aucune liste manuelle n’est nécessaire. L’autorisation de collecte reste nécessaire ; aucune restriction HTTP, authentification, quota ou robots.txt invérifiable n’est contourné. Les anciennes variables `*_ROBOTS_ALLOWED_PATHS` ne sont plus utilisées.

AniList enrichit les ID connus par lots de 50 au maximum via `id_in`. AniList et aniSearch conservent les résultats vérifiés après une erreur temporaire avec le statut `partial` ; il ne s'agit pas d'un catalogue complet.
