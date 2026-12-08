> **KI-unterstütztes Projekt:** Mit Unterstützung von KI entwickelt.

<p align="center">
  <a href="../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <strong>Deutsch</strong> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.it.md">Italiano</a>
</p>

# anime-mapping-db

[![CI](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml)
[![Releases](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/release.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/releases)
[![Python](https://img.shields.io/badge/Python-3.11--3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license](https://img.shields.io/badge/Code-Apache%202.0-D22128.svg)](../LICENSE)
[![Data license](https://img.shields.io/badge/Data-Upstream%20terms-555555.svg)](../DATA_LICENSE.md)

Wiederverwendbarer SQLite-Katalog zur Zuordnung von Anime-IDs verschiedener Dienste. Stabile AMDB-IDs, Herkunft, alternative Titel und Mehrdeutigkeiten bleiben getrennt dokumentiert.

In neuen Releases entspricht ein Namespace einer Quelle. `source_namespaces` enthält die Quellen; `source_identifier_types` unterscheidet Entitätstyp und ID-Art (etwa `id` und `slug`). `typed_identifier_registry` und `typed_identifier_aliases` ermöglichen typisierte Abfragen. Bestehende Graphschlüssel und Abfragen bleiben kompatibel; mehrdeutige Werte werden nicht automatisch aufgelöst.

<a name="database-overview"></a>

<!-- BEGIN AUTO-GENERATED DATABASE STATS -->
## Datenbank in Zahlen

Dieses Release enthält **35,201 indexierte AMDB-Identitätsgruppen**. Das ist eine Datenbankkennzahl, **keine verifizierte Anzahl unterschiedlicher Anime-Titel**.

| Kennzahl | Wert |
| --- | ---: |
| Indexierte AMDB-Identitätsgruppen | **35,201** |
| Provider-ID-Namensräume | **73** |
| Quelldatensätze | **58** |
| Akzeptierte Mapping-Kanten | **1,357,394** |
| Sichere gerichtete Routen | **2,644,980** |
| Mehrdeutige Zuordnungsrichtungen | **23,345** |
| Quellrecords | **928,258** |
| Evidenzbeziehungen | **2,482,509** |
| SQLite-Größe | **210.2 MiB** |
| Komprimierte SQLite-Größe | **54.7 MiB** |

<a name="database-ambiguity"></a>

<details>
<summary>Mehrdeutige Zuordnungen und Umfangsunterschiede</summary>

Eine mehrdeutige Richtung bedeutet, dass eine Quell-ID mehrere akzeptierte Kandidaten in einem Ziel-Namespace besitzt, nicht zwingend eine fehlerhafte Zuordnung verschiedener Werke. Häufige Ursachen sind unterschiedliche Serien- und Staffelgrenzen, geteilte Staffeln, Specials, Episodenbereiche und Zusammenfassungen. Auch veraltete oder widersprüchliche Quelldaten sind möglich. Eine automatische Auswahl bleibt gesperrt; die ursprünglichen Belege bleiben erhalten.

Betroffene externe IDs: **12,396**. Doppelte (Anbieter, ID)-Schlüssel: **0**. Die Zahl bestätigter Zuordnungsfehler ist nicht ermittelt.

### Belegte Unterschiede der Zuordnungsebene

| Kennzahl | Wert |
| --- | ---: |
| Serie / verschiedene Staffeln | **7,872** |
| Teile derselben Staffel | **211** |
| Specials / weitere Episodengruppen | **716** |
| Disjunkte Episodenbereiche | **104** |
| Disjunkte Film-Episodenbereiche | **0** |
| Belege vorhanden, Ursache nicht geklärt | **7,017** |
| Keine unterstützten Belege zur Zuordnungsebene | **7,425** |

Eine konkrete Kategorie setzt explizite Belege für alle Kandidaten in einem Datensatz voraus. Sie beschreibt die Struktur der Zuordnung, nicht deren unabhängig geprüfte Richtigkeit.

</details>

<a name="database-performance"></a>

<details>
<summary>Lokale Abfrageleistung</summary>

| Kennzahl | Pro Abfrage | Offene Sitzung |
| --- | ---: | ---: |
| Median | **1.210 ms** | **0.051 ms** |
| Mittelwert | **1.216 ms** | **0.055 ms** |
| p95 | **1.263 ms** | **0.085 ms** |
| p99 | **1.316 ms** | **0.110 ms** |
| Sequentielle Abfragen/s | **822** | **18,232** |

Sitzungsaufbau und Aufwärmen ausgeschlossen; identische Ergebnisse geprüft.

| Operation — Median (ms) | Pro Abfrage | Offene Sitzung |
| --- | ---: | ---: |
| Titel | **1.104 ms** | **0.033 ms** |
| Titelsuche | **1.042 ms** | **0.031 ms** |
| Sprachfilter | **1.056 ms** | **0.035 ms** |
| AMDB-Gruppe | **1.069 ms** | **0.034 ms** |

Sequentielle MappingResolver-Lookups auf der Release-SQLite mit warmem Cache, Linux / Python 3.12 / SQLite 3.46.1. 300 IDs × 2 Runden; keine Netzwerklatenz.

Benchmark-Ergebnisse hängen von Hardware (CPU, RAM und Speicher), Betriebssystem, SQLite-/Python-Versionen, Cache-Zustand und gleichzeitiger Last ab. Die Messwerte gelten für die Testumgebung und garantieren keine bestimmte Leistung.

</details>

Release-Snapshot: **2026-12-08**, [v2026.12.08.70](https://github.com/anime-db-project/anime-mapping-db/releases/tag/v2026.12.08.70). [Aktuelles Manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json).

<!-- END AUTO-GENERATED DATABASE STATS -->

<a id="start-here"></a>

**Erste Schritte.** Lade die [SQLite-Release](https://github.com/anime-db-project/anime-mapping-db/releases/latest) herunter und nutze Resolver, SQL oder komprimierte TSV-/JSONL-Exporte. ID-Zuordnungen können sich auf unterschiedliche Staffel- oder Episodenbereiche beziehen.

<a id="contents"></a>

<details>
<summary><strong>Inhalt und Navigation</strong></summary>

Die Kernstatistik bleibt sichtbar; weitere Informationen lassen sich gezielt aufklappen.

- [Datenbankstatistik](#database-overview)
- [Direktzugriff](#start-here)
- **Projekt verwenden**
  - [Funktionen](#section-01)
  - [Identität und Zuordnungsregeln](#section-02)
  - [Datenquellen](#section-03)
  - [Unabhängige Erfassung von Titeln und Alternativtiteln](#section-04)
  - [Eingaben und Herkunft](#section-05)
  - [Aufbau der Datenbanken](#section-06)
  - [Schnellstart](#section-07)
- **Datenmodell und Betrieb**
  - [Resolver verwenden](#section-08)
  - [Möglichkeiten der Datenbanknutzung](#section-09)
  - [Konfidenz und Konflikte](#section-10)
  - [Datenbanken und Releases](#section-11)
  - [Release-Dateien und Nutzung](#section-12)
  - [Prüfung und Entwicklung](#section-13)
  - [Dokumentation](#section-14)
  - [Lizenz und Quellenangaben](#section-15)

</details>

**Anleitungen und technische Referenz.** Wichtige Anleitungen sind sichtbar; große Nachschlagewerke lassen sich bei Bedarf aufklappen.

<a name="funktionen"></a>
<a name="section-01"></a>

## Funktionen

- Dauerhafte `amdb:<anchor_id>`-Kennungen über mehrere Builds hinweg.
- Quellenübergreifende Zuordnungen mit belegbarer Konfidenz und Konfliktbehandlung.
- Direkte, mehrdeutigkeitsfreie Auflösung statt unkontrollierter Graph-Traversierung.
- Getrennte kompakte Laufzeit- und ausführliche Evidenzdatenbanken.
- Versionierte Releases mit komprimierten DBs, Textexporten, Manifesten und Prüfsummen.

<a name="identität-und-zuordnungsregeln"></a>
<a name="section-02"></a>

## Identität und Zuordnungsregeln

Anime Mapping DB stellt mit `amdb:<anchor_id>` eine eigene, dauerhaft stabile Titelkennung unabhängig von MAL, AniList und weiteren Diensten bereit. Diese darf über Builds hinweg gespeichert werden. `entity_id` ist dagegen nur ein dichter interner SQLite-Schlüssel einer bestimmten Datenbankversion.

Externe Kennungen sind `(provider, external_id)`-Knoten. Bestätigte Knoten können eine Projekteinheit bilden, allerdings dürfen nicht zwei unterschiedliche IDs desselben Anbieters in einer Einheit landen. Mehrdeutige Zuordnungen werden nicht erraten.

Bei Neubauten bleiben Anker für unveränderte oder erweiterte Einheiten erhalten. Gültige Zusammenführungen behalten einen Anker und speichern Weiterleitungen; Aufspaltungen erhalten nötigenfalls neue Kennungen. Ehemalige IDs werden nicht für fremde Titel wiederverwendet.

```text
(provider, external_id) ──accepted edge── (provider, external_id)
          \                         /
           \── stable amdb:<anchor_id> ──/
                   │
              anchor redirects
```

<a name="datenquellen"></a>
<a name="section-03"></a>

<details>
<summary><strong>Datenquellen</strong></summary>



</details>

<a name="unabhängige-erfassung-von-titeln-und-alternativtiteln"></a>
<a name="section-04"></a>

<details>
<summary><strong>Unabhängige Erfassung von Titeln und Alternativtiteln</strong></summary>

Neue Metadaten-Collector: An1me, AnimeZone, FrixySubs, AnimeXin, Anoboye, DonghuaStream, Lucifer Donghua, FRAnime, AnimeAV1, Latanime, MonosChinos, AnimeONE (nicht AnimeOn) und Proxer. Sammlung und Weitergabe erfordern `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1`; Proxer benötigt das Secret `MAPPINGS_PROXER_API_KEY`. Animeyard und Voiranime sind optional. AniZone nutzt die geprüfte öffentliche Livewire-Paginierung für IDs und Titel. Tsukuyomi unterstützt die eigene ID, den Slug und explizite MAL-Referenzen, bleibt aber standardmäßig deaktiviert, da robots.txt /api/ verbietet. Nur mit ausdrücklicher Genehmigung für die Browse-API und Weitergabe beide Variablen auf 1 setzen. Die Ausnahme gilt nur für browse; spezifische Regeln und HTTP-Zugriffsverweigerungen bleiben wirksam. Telegram-Collector für OnWave-Forenthemen und Dublyazhnaya-Dateinamen sind standardmäßig deaktiviert und benötigen ausdrückliche Genehmigung und Authentifizierung. Keine Mediendateien oder Teilnehmerdaten. Konfigurationsdetails stehen in der englischen Version.

**Die Proxer-Erfassung ist bis auf Weiteres ausgesetzt**, bis eine neue API und eine bestätigte Genehmigung vorliegen. Kollektor, ID-Namensraum, Links und geprüfte Snapshots bleiben erhalten; Schlüssel und Variablen heben die Sperre nicht auf.

Das [Dublyazhnaya-Studioportfolio](https://dublyajnaya.studio/) liefert russische Anime- und Donghua-Titel sowie Kinopoisk-IDs aus öffentlichem JSON. Keine eigenen Studio-IDs; Dramen und Shows sind ausgeschlossen. Erlaubnis für Sammlung und Weitergabe: `MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED=1`; optionaler Schalter: `MAPPINGS_ENABLE_DUBLYAZHNAYA_TITLES`.

- [AnimeOn](https://api.animeon.cloud/api/anime) — native API; IDs, Titel und Alternativtitel.
- [AllAnime](https://api.allanime.day/api) — GraphQL, native API; IDs, Titel und Alternativtitel.
- [MyAnimeList](https://myanimelist.net/apiconfig/references/api/v2) — REST, native API; IDs, Titel und Alternativtitel.
- [Shikimori](https://shikimori.io/api/graphql) — GraphQL, native API; IDs, Titel und Alternativtitel.
- [Kitsu](https://kitsu.io/api/edge/anime) — JSON:API, native API; IDs, Titel und Alternativtitel.
- [AniList](https://docs.anilist.co/guide/terms-of-use) — GraphQL, native API; IDs, Titel und Alternativtitel.
- [soruly/anilist-chinese](https://github.com/soruly/anilist-chinese) — Chinesische Titel und Synonyme zu AniList-IDs (JSON-Dump, keine neuen Graphkanten).
- [AnimeGo](https://animego.me/anime) — Öffentliche Titelseiten: numerische ID, Slug, Namen, Aliase, URL und explizite Verweise. Graphübernahme erst nach Live-Prüfung.
- OnWave — Öffentlicher Katalog, eigene IDs, Titel und explizite Shikimori-Verweise. Vollständige Liste, täglich bis zu 800 Details; zunächst nur Referenzen.
- AnimeVost — Öffentliche Sitemap, numerische IDs und Slugs. Details nur mit separater Genehmigung; bei Ablehnung stoppen. Keine aus Slugs geratenen Namen.
- [Anixart](https://anixart-app.com) — Öffentliche Titelkarten, numerische IDs und alternative Namen. Autorisierte bekannte IDs in `MAPPINGS_ANIXART_RELEASE_IDS` (kommagetrennt) und tatsächliche Sammel- und Weitergabegenehmigung mit `MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED=1`. Bis zu 100 Karten pro Tag; kein vollständiger Katalogindex oder mobiles API. Zuordnung nur bei eindeutiger bestehender Gruppe, zwei exakten normalisierten Namen sowie gleichem Jahr, Format und Episodenzahl.
- BS.to — Serien- und Staffel-IDs getrennt; explizites Anime-Genre erforderlich. Kein Ausweichhost; Live-Sammlung ungeprüft.

**Datenumfang.** Die Mapping-Datenbank enthält IDs, Titel, quellenbezogene Werkformate (TV, Movie, OVA usw.), Links und Beziehungen. Erscheinungsjahr und Gesamtzahl der Episoden dienen nur der Sammlung und dem internen Abgleich; sie werden nicht in SQLite-Datenbanken, Modulen oder Exporten veröffentlicht. `WorkResolver.formats(provider, id)` liefert Formatangaben mit Quellenbezug; `WorkResolver.candidates(provider, id)` liefert Namenskandidaten ohne bestätigte Zuordnung. `WorkResolver.sequence_candidates(provider, id)` bewertet bis zu 100 Namens- und Formatkandidaten anhand gemeinsamer konfliktfreier Vorgänger und Fortsetzungen und gibt die ursprünglichen Belege zurück. Die AMDB-Zuordnung bleibt unverändert.


Die Berechtigung zur Sammlung und Weitergabe ist je Quelle zu bestätigen; AnimeVost-Details erfordern eine zusätzliche Genehmigung. `MAPPINGS_ONWAVE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_BSTO_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED=1`.

**Die Spracherkennung bewahrt die ursprünglichen Angaben: title_name_language_claims enthält source_language und language_basis. Unklare Sprachen bleiben und.**

Berechtigungen: `MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEGO_TITLES_PERMISSION_CONFIRMED=1` (nur mit entsprechender Genehmigung).
- [AniDB](https://anidb.net/api/anime-titles.xml.gz) — offizieller Titeldump.
- [AniSearch](https://api.anisearch.com) — nur bekannte IDs, schrittweise.
- [IMDb](https://developer.imdb.com/non-commercial-datasets/) — `title.basics.tsv.gz`, `title.akas.tsv.gz`: offizielle Titeldumps nur für bekannte IMDb-IDs von Anime.
- [Kodik](https://kodik-api.com/list) — `/list`, `/translations/v2` (material ID, translation ID, title, type).

Massenerfassung und Veröffentlichung erfordern eine entsprechende Freigabe (`MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1`). MAL benötigt das Secret `MAPPINGS_MAL_CLIENT_ID`. AniList untersagt Massenerfassung ohne Genehmigung. Neue Adapter sind durch Modultests geprüft, nicht durch eine vollständige Live-Erfassung. `title_names`, `title_catalogue_ids`, `title_catalogue_references`, `title_languages` und `title_source_languages` speichern Titel, IDs, Alternativtitel und Sprachabdeckung unabhängig von anime-db. Erfassung und Releases werden manuell gestartet.


Der Builder kombiniert konfigurierte Eingaben aus direkten Mapping-Datensätzen und streng geprüften ergänzenden Katalogen. Ergänzungen dürfen ohne unabhängige Bestätigung keine neue Titelidentität begründen. Quellen und Lizenzen stehen im Release-Manifest.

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
- [anilifecommunity/media-index](https://github.com/anilifecommunity/media-index) — nur fehlende Bangumi-, Kitsu- und Simkl-IDs mit zwei konfliktfreien Ankern; TVDB/TMDB sind ausgeschlossen. Es gelten die Bedingungen der Quelldaten.
- [AniLiberty API](https://api.anilibria.app/api/docs/v1/) — numerische Release-IDs mit expliziten MAL-/Shikimori-Verweisen; mehrdeutige Zuordnungen werden ausgeschlossen.
- [notwindstone/MALToAnything](https://github.com/notwindstone/MALToAnything) — historische SovetRomantica-IDs mit expliziten Shikimori-Referenzen.
- [MALSync](https://github.com/MALSync/MALSync) — explizite MAL-Staffelzuordnungen für Crunchyroll und Netflix, ohne Episodenversatz. Der tägliche Sammler prüft alle Anime-Adapter in einem separaten `malsync-inventory`; Testerwartungen sind keine Mapping-Belege.
- [Anime365](https://github.com/ragedrugg/anime365) — numerische Serien-IDs mit expliziten MAL-Referenzen.
- [Docchi](https://docchi.pl/) / [AnimeLib](https://animelib.org/) / ADKami — Docchi- und AnimeLib-Katalog-IDs; ADKami optional über `MAPPINGS_ADKAMI_SNAPSHOT_URL`.
- [YummyAnime / Yani](https://api.yani.tv/swagger) — optionaler Metadaten-Sammler, standardmäßig konfiguriert; Anbieterfreigabe und Anwendungstoken erforderlich (`MAPPINGS_ENABLE_YUMMYANI=1`, `MAPPINGS_YUMMYANI_APPLICATION_TOKEN`). Geplante Sammlung und Releases sind während der MALSync-Erweiterung pausiert; manuelle Starts bleiben verfügbar. `MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED=1`.
- [Annict](https://annict.com/en/terms/api) — Annict-Werkkatalog — explizite MAL-IDs, Intervall 168 Stunden. Nur mit Secret `MAPPINGS_ANNICT_ACCESS_TOKEN` und Anbieterfreigabe `MAPPINGS_ANNICT_PERMISSION_CONFIRMED=1`.
- [animap.id](https://animap.id/docs/map) — Mapping-Export per Einzelanfrage alle 48 Stunden; nur fehlende IDs mit zwei bestätigten Ankern.
- [athanasso/anime-offline-database](https://github.com/athanasso/anime-offline-database) — wöchentlicher ODbL-1.0-Export; abgeleitete Zuordnungen, keine unabhängige Bestätigung.
- [rensetsu/db.rensetsu.public-dump (SilverYasha)](https://github.com/rensetsu/db.rensetsu.public-dump)

`amdb:<anchor_id>` ist die stabile Titelkennung. Externe IDs sind belegte Aliasse; die interne `entity_id` gilt nur für den jeweiligen Build. Mehrdeutige Zuordnungen werden nicht willkürlich ausgewählt. [Identity contract](../docs/IDENTITY.md).

</details>

<a name="eingaben-und-herkunft"></a>
<a name="section-05"></a>

<details>
<summary><strong>Eingaben und Herkunft</strong></summary>

Der Builder lädt öffentliche Massendatensätze, speichert Quellbelege und erzeugt danach den Laufzeitgraphen. Datensätze erhalten Quellen- und Evidenzgruppen, sodass Spiegel und abgeleitete Daten nicht als unabhängige Bestätigung zählen.

Direkte Quellen können Kanten begründen. Ergänzende Kataloge wie AnimeAPI, AnimeAggregations, AnimeThemes-Kennungen und Wikidata-Multi-ID ergänzen nur nach Prüfung von mindestens zwei bereits bekannten, konfliktfreien Ankern. Das verhindert die Gleichsetzung von Titel, Staffel und Franchise.

Adressen, Hashes und Versionen stehen im Release-Manifest; `anime_mapping_db/config.py` enthält die Eingabekonfiguration. Für lokale SQLite-Auflösung ist keine externe REST-API nötig.

```text
1. Öffentliche Eingabedaten laden
2. Evidenz nach Herkunft gruppieren
3. Direkte Zuordnungen prüfen und bewerten
4. Konflikte und stabile AMDB-IDs bestimmen
5. Audit, Komprimierung und Paketierung
```

</details>

<a name="aufbau-der-datenbanken"></a>
<a name="section-06"></a>

<details>
<summary><strong>Aufbau der Datenbanken</strong></summary>

Die kompakte `mappings.db` enthält Knoten, akzeptierte und offene Kanten, gerichtete Konflikte, stabile Einheiten, Weiterleitungen und manuelle Übersteuerungen. Sie ist für direkte indexierte Abfragen ausgelegt.

Die getrennte `mappings-evidence.db` bewahrt Datensätze, Quellbeobachtungen, Evidenzgruppen und ursprüngliche Beziehungen. Reine ID-Resolver benötigen diese Datenbank nicht. Beide Dateien werden vor der Veröffentlichung geprüft.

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

<a name="schnellstart"></a>
<a name="section-07"></a>

## Schnellstart

Python 3.11+:

```bash
git clone https://github.com/anime-db-project/anime-mapping-db.git
cd anime-mapping-db
python -m pip install -e .
python -m anime_mapping_db build --force
python -m anime_mapping_db status
```

<a name="resolver-verwenden"></a>
<a name="section-08"></a>

## Resolver verwenden

Ein Lookup erhält Namespace und externe ID und liefert nur eindeutige direkte Ziele. Gleiche numerische Kennungen bei MAL und AniList beweisen ohne belegte Kante keine Gleichheit.

Anwendungen können den Python-Resolver oder SQLite verwenden. Die stabilen AMDB-IDs liegen in Entity- und Anchor-Tabellen; vermeiden Sie unbeschränkte rekursive Verknüpfungen.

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

<a name="möglichkeiten-der-datenbanknutzung"></a>
<a name="section-09"></a>

## Möglichkeiten der Datenbanknutzung

Die Release-Dateien können ohne eigenen Build oder API-Schlüssel für lokale ID-Abfragen verwendet werden. Wählen Sie je nach Anwendungsfall:

- **Python-Integration.** `MappingResolver` für Zuordnungen in Bots, Webseiten und Medienkatalogen.
- **Direktes SQLite.** SQLite-Treiber in Python, Rust, Go, Node.js und weiteren Sprachen ohne Netzwerk.
- **Datenimport und Analysen.** TSV/JSONL in Datenbanken, Suchindizes und ETL-Prozesse importieren.
- **Gemeinsame Titelreferenz.** `amdb:<anchor_id>` speichern und mit anderen Projekten verknüpfen.
- **Quellenprüfung.** Die Evidenzdatenbank zur Nachverfolgung fraglicher Zuordnungen verwenden.

Die veröffentlichte SQLite-Datei kann ohne Kompilierung heruntergeladen werden:

```bash
curl -fL -o mappings.db \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db
```

Für `MappingResolver` zuerst das Python-Paket installieren (`python -m pip install -e .`):

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("mappings.db")
if resolver.available:
    matches = resolver.resolve({"mal": "1"})
    print(matches)  # Verified, direct and conflict-safe provider IDs
```

Beispiel für die stabile AMDB-ID und zugehörige Provider-IDs mit Pythons `sqlite3`:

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

Dieses SQL gibt **Mitglieder einer AMDB-Entität** wieder, nicht die streng gefilterten direkten Resolver-Routen. Für diese `MappingResolver.resolve()` verwenden und `anchor_id` statt `entity_id` speichern.

Portable TSV-/JSONL-Routen können mit `zstd` entpackt werden. Die Felder stehen im Release-Abschnitt.

```bash
curl -fL -o mappings.tsv.zst \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.tsv.zst
zstd -dc mappings.tsv.zst | head -n 5
```

Beim gemeinsamen Einsatz mit Timestamp DB kompatible Versionen auswählen sowie Manifeste und Prüfsummen validieren.

<a name="konfidenz-und-konflikte"></a>
<a name="section-10"></a>

<details>
<summary><strong>Konfidenz und Konflikte</strong></summary>

Die Konfidenz berücksichtigt die stärkste Quelle, unabhängige Evidenzgruppen und zusätzliche Belege. Eine ausreichend starke Einzelquelle oder zwei unabhängige Gruppen können eine Kante bestätigen. Schwächere Verbindungen bleiben Kandidaten.

Konflikte sind gerichtet: `A → B` kann uneindeutig sein, obwohl die Umkehrung sicher ist. Manuelle Entscheidungen können gezielt annehmen oder verwerfen und bewahren eine Historie. Ihre Folgen für andere Verbraucher müssen berücksichtigt werden.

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

<a name="datenbanken-und-releases"></a>
<a name="section-11"></a>

## Datenbanken und Releases

Für Anwendungen stehen `mappings.db.zst` und `manifest.json` im neuesten Release bereit. `mappings-evidence.db.zst` enthält Herkunftsnachweise; `mappings.tsv.zst` und `mappings.jsonl.zst` sind portable Exporte. Geplante Releases erscheinen bei Änderungen der Datenquellen.

- [Latest release](https://github.com/anime-db-project/anime-mapping-db/releases/latest)
- [Runtime database (zstd)](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db.zst)
- [Release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json)

```text
data/mappings/mappings.db
data/mappings/mappings-evidence.db
```

<a name="release-dateien-und-nutzung"></a>
<a name="section-12"></a>

## Release-Dateien und Nutzung

Jedes Release enthält Laufzeit- und Evidenzdatenbanken, zstd-Dateien, portable gerichtete Exporte, ein Manifest und SHA-256. Die Textformate enthalten bereinigte eindeutige Resolver-Routen statt roher Graphkanten.

`manifest.json` ist die maßgebliche Quelle für Schemas, Dateigrößen, Quellversionen, Hashes, Zahlen und Fingerprints. Diese Werte ändern sich; feste Gesamtzahlen im README wären veraltet. Prüfen Sie heruntergeladene Dateien anhand der Checksums.

Releases werden nach Änderungen, regelmäßigen Quellprüfungen, Tags oder manuell erzeugt. Unveränderte Quellen können einen geplanten Release verhindern. GitHub liefert Quellarchive bereits standardmäßig.

| Datei | Zweck |
| --- | --- |
| `mappings.db` | Kompakte Laufzeit-SQLite |
| `mappings.db.zst` | Komprimierte Runtime-DB |
| `mappings-evidence.db.zst` | Komprimierte Evidenz-DB |
| `mappings.tsv.zst` | Gerichtete TSV-Routen |
| `mappings.jsonl.zst` | Gerichtete JSON-Lines-Routen |
| `manifest.json` | Schema, Quellen, Umfang und Hashes |
| `SHA256SUMS` | SHA-256-Prüfsummen |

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

`source_provider` — Quellanbieter; `source_id` — Quell-ID; `target_provider` — Zielanbieter; `target_id` — Ziel-ID; `confidence` — Konfidenz; `evidence_count` — Beleganzahl; `evidence_group_count` — Unabhängige Gruppen; `max_weight` — Maximalgewicht; `origin` — Herkunft

<a name="prüfung-und-entwicklung"></a>
<a name="section-13"></a>

<details>
<summary><strong>Prüfung und Entwicklung</strong></summary>

CI prüft Tests, Formatierung, SQLite-Integrität, Anker, Redirects, Vertrauen, Konflikte und Release-Pakete. Neue Importer sollten zusammen mit Tests geändert werden.

```bash
python -m pip install -e .
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```

[Identitätsvertrag](../docs/IDENTITY.md)

</details>

<a name="dokumentation"></a>
<a name="section-14"></a>

## Dokumentation

- [Identity and matching](../docs/IDENTITY.md)
- [Data licensing](../DATA_LICENSE.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
- [anime-db-bot](https://github.com/anime-db-project/anime-db-bot) · [anime-timestamp-db](https://github.com/anime-db-project/anime-timestamp-db)

<a name="lizenz-und-quellenangaben"></a>
<a name="section-15"></a>

## Lizenz und Quellenangaben

Der Code ist Apache-2.0-lizenziert. Kompilierte Daten unterliegen Drittanbieterbedingungen, darunter ODbL/DbCL und Namensnennungspflichten. Vor der Weitergabe beide Lizenzdokumente lesen. [Apache-2.0](../LICENSE) · [DATA_LICENSE.md](../DATA_LICENSE.md) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Quellenressourcen werden getrennt von Titellinks in `source_links` und `source_link_evidence` gespeichert. Mehrere primäre oder zusätzliche Websites, Kanäle und API-Endpunkte sind möglich. `URLResolver.source_links(source, link_type=None, primary_only=False, language=None)` liefert Typ, Zugriff und Herkunft; `source_link_evidence(source)` liefert die Nachweise. Öffentlich veröffentlichte Einladungen werden manuell geprüft. Automatische Angaben stammen aus beobachteten Titeldomains und konfigurierten Endpunkten, ohne zusätzliche Anfragen oder ID-Gleichsetzungen.

**Franchises und unabhängige Daten.** Works (`mappings-works.db` mit Registry) enthält quellenspezifische Franchise-Mitgliedschaften, Titelbeziehungen, Episoden-, Staffel- und Material-IDs, Namen und offizielle Ressourcen. Ein Franchise-Schlüssel (`franchise:<provider>:<id>`) führt keine AMDB-Titel zusammen. `WorkResolver.relations_for_amdb(anchor)`, `franchises_for(provider, id)`, `franchise_members(key)`, `resources(provider, id)`, `names(provider, id)` und `unmatched(provider)` stellen diese Daten bereit. Namens- und Metadatenübereinstimmungen sind nur Kandidaten; automatische Zuordnung erfordert zwei konsistente explizite Verweise auf dieselbe vorhandene AMDB-Gruppe.

Das `amfr:`-Register gruppiert Franchises nur bei gleicher beobachteter Mitgliedschaft aus mindestens zwei bestätigten AMDB-Titeln und einem gemeinsamen expliziten Namen, ohne Konflikte oder konkurrierende Franchises derselben Quelle. Native Schlüssel bleiben Aliasse. AniLiberty-Franchises sind optional: `MAPPINGS_ENABLE_ANILIBERTY_FRANCHISES_TITLES=1` und `MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED=1` nur nach Genehmigung.

**Explizite robots.txt-Genehmigung.** Nur mit Genehmigung des Betreibers für die festgelegten Metadatenpfade: Repository-Variable `MAPPINGS_<SOURCE>_ROBOTS_PERMISSION_CONFIRMED=1`. Pfade sind im Code definiert; keine manuelle Liste erforderlich. Die bestehende Sammlungsgenehmigung bleibt erforderlich. HTTP-Zugriffsbeschränkungen, Authentifizierung, Quoten und nicht überprüfbare robots.txt-Dateien bleiben wirksam. Die alten `*_ROBOTS_ALLOWED_PATHS`-Variablen werden nicht mehr verwendet.

AniList ergänzt Metadaten bekannter IDs in Gruppen bis 50 über `id_in`. AniList und aniSearch behalten bei vorübergehenden Fehlern geprüfte Zwischenergebnisse als `partial`; dies ist kein vollständiger Katalog.
