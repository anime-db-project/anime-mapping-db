> **Progetto sviluppato con il supporto dell’IA.**

<p align="center">
  <a href="../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <strong>Italiano</strong>
</p>

# anime-mapping-db

[![CI](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml)
[![Releases](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/release.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/releases)
[![Python](https://img.shields.io/badge/Python-3.11--3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license](https://img.shields.io/badge/Code-Apache%202.0-D22128.svg)](../LICENSE)
[![Data license](https://img.shields.io/badge/Data-Upstream%20terms-555555.svg)](../DATA_LICENSE.md)

Catalogo SQLite riutilizzabile per collegare ID anime tra servizi. Conserva identità AMDB stabili, fonti, nomi alternativi e ambiguità senza unificazioni arbitrarie.

Nelle nuove versioni, ogni namespace corrisponde a una fonte. `source_namespaces` registra le fonti e `source_identifier_types` distingue il tipo di entità e di identificatore (ad esempio `id` e `slug`). `typed_identifier_registry` e `typed_identifier_aliases` consentono query tipizzate. Le chiavi del grafo e le query precedenti restano compatibili; i valori ambigui non vengono risolti automaticamente.

<a name="database-overview"></a>

<!-- BEGIN AUTO-GENERATED DATABASE STATS -->
## Il database in numeri

Questa versione contiene **35,201 gruppi di identità AMDB indicizzati**. È una misura del database, **non un conteggio verificato di titoli anime unici**.

| Indicatore | Valore |
| --- | ---: |
| Gruppi di identità AMDB indicizzati | **35,201** |
| Namespace di ID | **73** |
| Dataset sorgenti | **58** |
| Collegamenti accettati | **1,357,394** |
| Percorsi diretti sicuri | **2,644,980** |
| Percorsi di corrispondenza ambigui | **23,345** |
| Record sorgenti | **928,258** |
| Relazioni di prova | **2,482,509** |
| Dimensione SQLite | **210.2 MiB** |
| SQLite compresso | **54.7 MiB** |

<a name="database-ambiguity"></a>

<details>
<summary>Corrispondenze ambigue e differenze di ambito</summary>

Un percorso ambiguo indica che un ID sorgente ha più candidati accettati nello spazio di destinazione, non necessariamente un'associazione errata tra opere diverse. Cause frequenti sono i diversi confini di serie e stagioni, le stagioni divise, gli speciali, gli intervalli di episodi e le raccolte. Sono possibili anche dati sorgente obsoleti o contraddittori. La selezione automatica resta bloccata e le prove originali sono conservate.

ID esterni interessati: **12,396**. Chiavi (fornitore, ID) duplicate: **0**. Il numero di errori di corrispondenza confermati non è stato determinato.

### Differenze di ambito documentate

| Indicatore | Valore |
| --- | ---: |
| Serie / stagioni differenti | **7,872** |
| Parti della stessa stagione | **211** |
| Speciali / altri gruppi di episodi | **716** |
| Intervalli di episodi disgiunti | **104** |
| Intervalli di episodi di film disgiunti | **0** |
| Prove presenti, causa non determinata | **7,017** |
| Nessuna prova di ambito supportata | **7,425** |

Una categoria specifica richiede prove esplicite per tutti i candidati in un unico dataset. Descrive la struttura della corrispondenza, non la sua correttezza verificata in modo indipendente.

</details>

<a name="database-performance"></a>

<details>
<summary>Prestazioni di ricerca locale</summary>

| Indicatore | Per query | Sessione aperta |
| --- | ---: | ---: |
| Mediana | **1.210 ms** | **0.051 ms** |
| Media | **1.216 ms** | **0.055 ms** |
| p95 | **1.263 ms** | **0.085 ms** |
| p99 | **1.316 ms** | **0.110 ms** |
| Query sequenziali/s | **822** | **18,232** |

Apertura e riscaldamento esclusi; risultati identici verificati.

| Operazione — Mediana (ms) | Per query | Sessione aperta |
| --- | ---: | ---: |
| Titoli | **1.104 ms** | **0.033 ms** |
| Ricerca titoli | **1.042 ms** | **0.031 ms** |
| Ricerca per lingua | **1.056 ms** | **0.035 ms** |
| Gruppo AMDB | **1.069 ms** | **0.034 ms** |

Query sequenziali MappingResolver con cache calda sul DB della release, Linux / Python 3.12 / SQLite 3.46.1. 300 ID × 2 round; non misura la latenza delle API.

I risultati dipendono dall’hardware (CPU, RAM e archiviazione), dal sistema operativo, dalle versioni di SQLite/Python, dallo stato della cache e dal carico concorrente. Le misurazioni descrivono l’ambiente di test, non prestazioni garantite.

</details>

Snapshot della release: **2026-12-08**, [v2026.12.08.70](https://github.com/anime-db-project/anime-mapping-db/releases/tag/v2026.12.08.70). [Manifest attuale](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json).

<!-- END AUTO-GENERATED DATABASE STATS -->

<a id="start-here"></a>

**Per iniziare.** Scarica la [SQLite della release](https://github.com/anime-db-project/anime-mapping-db/releases/latest) e usa resolver, SQL o esportazioni compresse TSV/JSONL. Gli ID di fonti diverse possono riferirsi a stagioni o episodi con confini differenti.

<a id="contents"></a>

<details>
<summary><strong>Indice e navigazione</strong></summary>

La tabella principale rimane visibile; espandi solo gli approfondimenti necessari.

- [Statistiche dei database](#database-overview)
- [Collegamenti principali](#start-here)
- **Utilizzare il progetto**
  - [Funzionalità](#section-01)
  - [Identità e regole di associazione](#section-02)
  - [Fonti dei dati](#section-03)
  - [Raccolta indipendente di titoli e alias](#section-04)
  - [Input e provenienza](#section-05)
  - [Struttura dei database](#section-06)
  - [Avvio rapido](#section-07)
- **Dati e funzionamento**
  - [Utilizzo del resolver](#section-08)
  - [Come utilizzare il database](#section-09)
  - [Affidabilità e conflitti](#section-10)
  - [Database e release](#section-11)
  - [File delle release e integrazione](#section-12)
  - [Verifiche e sviluppo](#section-13)
  - [Documentazione](#section-14)
  - [Licenza e attribuzioni](#section-15)

</details>

**Guide e riferimenti tecnici.** Le guide essenziali restano aperte; i riferimenti approfonditi si possono espandere.

<a name="funzionalità"></a>
<a name="section-01"></a>

## Funzionalità

- Identificatori `amdb:<anchor_id>` stabili tra ricompilazioni.
- Corrispondenze con prove, livello di affidabilità e gestione prudente dei conflitti.
- Risoluzione diretta senza attraversamenti arbitrari del grafo.
- Database runtime compatto separato dall'archivio dettagliato delle prove.
- Release con DB compressi, esportazioni testuali, manifest e checksum.

<a name="identità-e-regole-di-associazione"></a>
<a name="section-02"></a>

## Identità e regole di associazione

Anime Mapping DB offre `amdb:<anchor_id>` come identità stabile del progetto, indipendente da MAL, AniList e altri servizi. Può essere conservata tra build. `entity_id` invece è una chiave interna SQLite valida solo per quella specifica versione del database.

Gli ID esterni sono nodi `(provider, external_id)`. Nodi verificati possono formare una sola entità, ma due ID distinti dello stesso provider non vengono compressi in un unico titolo. Le relazioni ambigue restano irrisolte.

Le ricompilazioni mantengono gli anchor delle entità riconosciute. Le fusioni valide conservano una chiave e aggiungono redirect; le separazioni ricevono nuove chiavi senza riciclare ID dismessi. Questo garantisce riferimenti coerenti nelle banche dati collegate.

```text
(provider, external_id) ──accepted edge── (provider, external_id)
          \                         /
           \── stable amdb:<anchor_id> ──/
                   │
              anchor redirects
```

<a name="fonti-dei-dati"></a>
<a name="section-03"></a>

<details>
<summary><strong>Fonti dei dati</strong></summary>



</details>

<a name="raccolta-indipendente-di-titoli-e-alias"></a>
<a name="section-04"></a>

<details>
<summary><strong>Raccolta indipendente di titoli e alias</strong></summary>

Nuovi collector di metadati: An1me, AnimeZone, FrixySubs, AnimeXin, Anoboye, DonghuaStream, Lucifer Donghua, FRAnime, AnimeAV1, Latanime, MonosChinos, AnimeONE (distinto da AnimeOn) e Proxer. Raccolta e ridistribuzione richiedono `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1`; Proxer richiede il secret `MAPPINGS_PROXER_API_KEY`. Animeyard e Voiranime sono opzionali. AniZone usa la paginazione pubblica Livewire verificata per ID e titoli. Tsukuyomi supporta ID nativi, slug e riferimenti MAL espliciti, ma è disattivato per impostazione predefinita perché robots.txt vieta /api/. Solo con autorizzazione esplicita per l’API browse e la ridistribuzione, impostare entrambe le variabili a 1. L’eccezione riguarda solo browse; restrizioni specifiche e rifiuti HTTP restano applicati. I collector Telegram dei topic OnWave e dei nomi dei file Dublyazhnaya sono disattivati per impostazione predefinita e richiedono autorizzazione e autenticazione esplicite. Non raccolgono media o dati dei partecipanti. Per la configurazione vedere la versione inglese.

**La raccolta Proxer è sospesa a tempo indeterminato** in attesa della nuova API e dell'autorizzazione confermata. Il collettore, gli ID, i link e gli snapshot convalidati restano disponibili; chiavi e variabili non annullano la sospensione.

Il [catalogo Dublyazhnaya](https://dublyajnaya.studio/) fornisce titoli russi di anime e donghua e ID Kinopoisk tramite JSON pubblico. Nessun ID nativo dello studio; drama e show esclusi. Autorizzazione alla raccolta e ridistribuzione: `MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED=1`; opzione: `MAPPINGS_ENABLE_DUBLYAZHNAYA_TITLES`.

- [AnimeOn](https://api.animeon.cloud/api/anime) — API nativa; ID, titoli e alias.
- [AllAnime](https://api.allanime.day/api) — GraphQL, API nativa; ID, titoli e alias.
- [MyAnimeList](https://myanimelist.net/apiconfig/references/api/v2) — REST, API nativa; ID, titoli e alias.
- [Shikimori](https://shikimori.io/api/graphql) — GraphQL, API nativa; ID, titoli e alias.
- [Kitsu](https://kitsu.io/api/edge/anime) — JSON:API, API nativa; ID, titoli e alias.
- [AniList](https://docs.anilist.co/guide/terms-of-use) — GraphQL, API nativa; ID, titoli e alias.
- [soruly/anilist-chinese](https://github.com/soruly/anilist-chinese) — Titoli e sinonimi cinesi per ID AniList (JSON, senza nuovi archi).
- [AnimeGo](https://animego.me/anime) — Schede pubbliche: ID numerico, slug, titoli, alias, URL e riferimenti espliciti. Nessuna promozione nel grafo prima della verifica dal vivo.
- OnWave — Catalogo pubblico, ID nativi, titoli e riferimenti espliciti a Shikimori. Elenco completo, fino a 800 dettagli al giorno; solo riferimenti prima della verifica.
- AnimeVost — Sitemap pubblico, ID numerici e slug. Dettagli con permesso separato; arresto in caso di rifiuto. Nessun titolo dedotto dallo slug.
- [Anixart](https://anixart-app.com) — Schede pubbliche, ID numerici, titoli e alias. Indicare gli ID noti e autorizzati in `MAPPINGS_ANIXART_RELEASE_IDS` (separati da virgole) e confermare i diritti di raccolta e ridistribuzione con `MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED=1`. Fino a 100 schede al giorno; nessun indice completo o API mobile. Associazione a un gruppo esistente univoco con due nomi normalizzati esatti e anno, formato e numero totale di episodi coincidenti.
- BS.to — ID di serie e stagione separati; genere Anime esplicito. Nessun host alternativo; raccolta reale non verificata.

**Ambito dei dati.** Il database di corrispondenze conserva identificatori, titoli, formati delle opere (TV, Movie, OVA, ecc.) attribuiti alle fonti, link e relazioni. L’anno di uscita e il numero totale di episodi sono usati solo per la raccolta e il confronto interno; non sono pubblicati in SQLite, nei moduli o nelle esportazioni. `WorkResolver.formats(provider, id)` restituisce i formati per fonte; `WorkResolver.candidates(provider, id)` propone corrispondenze per nome, non associazioni confermate. `WorkResolver.sequence_candidates(provider, id)` ordina fino a 100 candidati per titolo e formato tramite prequel o sequel comuni senza conflitti e restituisce le prove originali. Non modifica le corrispondenze AMDB.


Confermare i diritti di raccolta e ridistribuzione per ogni fonte; i dettagli AnimeVost richiedono un’autorizzazione aggiuntiva. `MAPPINGS_ONWAVE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_BSTO_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED=1`.

**L’inferenza conserva le etichette originali: title_name_language_claims espone source_language e language_basis. Le lingue dubbie restano und.**

Permessi: `MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEGO_TITLES_PERMISSION_CONFIRMED=1` (solo con le autorizzazioni necessarie).
- [AniDB](https://anidb.net/api/anime-titles.xml.gz) — dump ufficiale dei titoli.
- [AniSearch](https://api.anisearch.com) — solo ID noti, in modo incrementale.
- [IMDb](https://developer.imdb.com/non-commercial-datasets/) — `title.basics.tsv.gz`, `title.akas.tsv.gz`: dump ufficiali dei titoli limitati agli ID IMDb di anime noti.
- [Kodik](https://kodik-api.com/list) — `/list`, `/translations/v2` (material ID, translation ID, title, type).

La raccolta di massa e la pubblicazione richiedono autorizzazione (`MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1`). MAL richiede il secret `MAPPINGS_MAL_CLIENT_ID`. AniList vieta la raccolta di massa senza autorizzazione. I nuovi adattatori hanno superato i test unitari; la raccolta completa dal vivo non è ancora verificata. `title_names`, `title_catalogue_ids`, `title_catalogue_references`, `title_languages` e `title_source_languages` conservano titoli, ID, alias e copertura linguistica senza dipendere da anime-db. Raccolta e release sono avviate manualmente.


Il builder combina input configurati fra dataset di mapping diretti e cataloghi supplementari verificati. Gli input aggiuntivi non possono creare nuove identità senza conferme indipendenti. Fonti e licenze sono riportate nel manifest.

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
- [anilifecommunity/media-index](https://github.com/anilifecommunity/media-index) — solo ID Bangumi, Kitsu e Simkl mancanti, con due anchor senza conflitti; TVDB/TMDB sono esclusi. Restano valide le condizioni dei dati originali.
- [AniLiberty API](https://api.anilibria.app/api/docs/v1/) — ID numerici delle release con riferimenti espliciti a MAL/Shikimori; collegamenti ambigui esclusi.
- [notwindstone/MALToAnything](https://github.com/notwindstone/MALToAnything) — ID storici SovetRomantica con riferimenti espliciti a Shikimori.
- [MALSync](https://github.com/MALSync/MALSync) — riferimenti MAL espliciti per stagioni Crunchyroll e Netflix, senza offset degli episodi. La raccolta giornaliera verifica tutti gli adattatori anime in `malsync-inventory`, senza usare le aspettative dei test come evidenza.
- [Anime365](https://github.com/ragedrugg/anime365) — ID numerici delle serie con riferimenti MAL espliciti.
- [Docchi](https://docchi.pl/) / [AnimeLib](https://animelib.org/) / ADKami — ID Docchi e AnimeLib; ADKami opzionale tramite `MAPPINGS_ADKAMI_SNAPSHOT_URL`.
- [YummyAnime / Yani](https://api.yani.tv/swagger) — raccolta opzionale, configurato per impostazione predefinita; richiede autorizzazione e token (`MAPPINGS_ENABLE_YUMMYANI=1`, `MAPPINGS_YUMMYANI_APPLICATION_TOKEN`). Raccolta e release pianificate sospese durante l'espansione MALSync; avvio manuale disponibile. `MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED=1`.
- [Annict](https://annict.com/en/terms/api) — Catalogo Annict — riferimenti MAL espliciti, intervallo di 168 ore. Richiede il secret `MAPPINGS_ANNICT_ACCESS_TOKEN` e autorizzazione `MAPPINGS_ANNICT_PERMISSION_CONFIRMED=1`.
- [animap.id](https://animap.id/docs/map) — esportazione ID in una richiesta ogni 48 ore; solo ID mancanti con due ancore confermate.
- [athanasso/anime-offline-database](https://github.com/athanasso/anime-offline-database) — esportazione settimanale ODbL-1.0; corrispondenze derivate, nessun voto indipendente.
- [rensetsu/db.rensetsu.public-dump (SilverYasha)](https://github.com/rensetsu/db.rensetsu.public-dump)

`amdb:<anchor_id>` è l'ID stabile del titolo. Gli ID esterni sono alias documentati; `entity_id` è valido solo nella singola build. Le corrispondenze ambigue non sono selezionate automaticamente. [Identity contract](../docs/IDENTITY.md).

</details>

<a name="input-e-provenienza"></a>
<a name="section-05"></a>

<details>
<summary><strong>Input e provenienza</strong></summary>

Il builder carica dataset pubblici, registra le prove di origine e poi crea il grafo runtime. Ogni record mantiene origine e gruppo indipendente, evitando di contare come voti distinti copie e mirror.

Le fonti dirette creano collegamenti verificabili. AnimeAPI, AnimeAggregations, riferimenti AnimeThemes e Wikidata multi-ID arricchiscono solo entità già confermate con almeno due anchor esistenti e coerenti. Così non si confondono adattamenti, stagioni e franchising.

URL, hash e versioni sono documentati nel manifest; `anime_mapping_db/config.py` definisce gli input. Per risolvere ID si legge la SQLite locale, senza REST di terzi.

```text
1. Acquisire dataset pubblici
2. Raggruppare prove per fonte indipendente
3. Valutare e validare legami diretti
4. Gestire conflitti e ID stabili
5. Audit, compressione e rilascio
```

</details>

<a name="struttura-dei-database"></a>
<a name="section-06"></a>

<details>
<summary><strong>Struttura dei database</strong></summary>

La compatta `mappings.db` contiene nodi, archi, conflitti direzionali, entità stabili, redirect e modifiche manuali. È ottimizzata per lookup diretti indicizzati, non per percorsi ricorsivi senza vincoli.

La separata `mappings-evidence.db` conserva fonti, osservazioni, gruppi di prova e relazioni che giustificano i mapping. I consumatori di soli ID possono ometterla. Entrambe sono verificate prima di essere pubblicate.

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

<a name="avvio-rapido"></a>
<a name="section-07"></a>

## Avvio rapido

Python 3.11+:

```bash
git clone https://github.com/anime-db-project/anime-mapping-db.git
cd anime-mapping-db
python -m pip install -e .
python -m anime_mapping_db build --force
python -m anime_mapping_db status
```

<a name="utilizzo-del-resolver"></a>
<a name="section-08"></a>

## Utilizzo del resolver

Una query usa il namespace e l'ID esterno e restituisce soltanto destinazioni dirette, accettate e non ambigue. Lo stesso numero in MAL e AniList non dimostra che le opere coincidano.

È disponibile un resolver Python oppure SQLite. Le tabelle delle entità e degli anchor contengono le identità stabili; non sostituire il lookup diretto con una traversata ricorsiva illimitata.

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

<a name="come-utilizzare-il-database"></a>
<a name="section-09"></a>

## Come utilizzare il database

Gli artefatti pubblicati sono file locali: per consultare gli ID non è necessario ricompilare o usare API key. Sono disponibili più modalità:

- **Integrazione Python.** Usare `MappingResolver` in bot, siti e cataloghi.
- **SQLite diretto.** Interrogare offline con driver SQLite per Python, Rust, Go, Node.js e altri linguaggi.
- **Import e analisi.** Caricare TSV/JSONL in altri database, indici e pipeline ETL.
- **Identità comune.** Memorizzare `amdb:<anchor_id>` e unire record di progetti differenti.
- **Controllo delle fonti.** Aprire il database delle prove per verificare mapping ambigui.

Scarica direttamente SQLite dalla release:

```bash
curl -fL -o mappings.db \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db
```

Installa il pacchetto del repository (`python -m pip install -e .`) per `MappingResolver`:

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("mappings.db")
if resolver.available:
    matches = resolver.resolve({"mal": "1"})
    print(matches)  # Verified, direct and conflict-safe provider IDs
```

Esempio di lettura dell'ID AMDB e dei relativi provider usando `sqlite3` di Python:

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

Questo SQL mostra **i membri dell'entità AMDB**, non i percorsi diretti filtrati del resolver. Per i mapping diretti usa `MappingResolver.resolve()` e salva `anchor_id`, non `entity_id`.

I percorsi TSV/JSONL si possono decomprimere con `zstd`; i campi sono documentati nella sezione release.

```bash
curl -fL -o mappings.tsv.zst \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.tsv.zst
zstd -dc mappings.tsv.zst | head -n 5
```

Per unire Timestamp DB usa release compatibili e verifica manifest e SHA-256.

<a name="affidabilità-e-conflitti"></a>
<a name="section-10"></a>

<details>
<summary><strong>Affidabilità e conflitti</strong></summary>

L'affidabilità considera il peso massimo della fonte, gruppi di prove indipendenti e conferme aggiuntive. Una fonte forte o due gruppi indipendenti possono confermare una relazione. I legami più deboli restano candidati.

I conflitti sono direzionali: `A → B` può essere ambiguo anche se il contrario è sicuro. Gli override manuali accettano o rifiutano singoli mapping con traccia delle modifiche; attenzione ai programmi che li riutilizzano.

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

<a name="database-e-release"></a>
<a name="section-11"></a>

## Database e release

Per integrarlo scaricare `mappings.db.zst` e `manifest.json` dall'ultima release. `mappings-evidence.db.zst` conserva le prove; `mappings.tsv.zst` e `mappings.jsonl.zst` sono esportazioni portabili. Le pubblicazioni programmate avvengono quando cambiano i dati delle fonti.

- [Latest release](https://github.com/anime-db-project/anime-mapping-db/releases/latest)
- [Runtime database (zstd)](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db.zst)
- [Release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json)

```text
data/mappings/mappings.db
data/mappings/mappings-evidence.db
```

<a name="file-delle-release-e-integrazione"></a>
<a name="section-12"></a>

## File delle release e integrazione

Le release includono database runtime ed evidence, versioni zstd, esportazioni testuali dirette, manifest e SHA-256. I file di testo rappresentano percorsi sicuri filtrati, non archi grezzi.

`manifest.json` è la fonte autorevole per schemi, dimensioni, versioni dei dati, hash, conteggi e fingerprint. Questi valori cambiano a ogni build, perciò non conviene fissarli nel README. Verificare i checksum dopo il download.

Le release possono seguire modifiche al codice, controlli pianificati, tag o avvii manuali. Se gli input non cambiano, il controllo automatico può non pubblicare nulla. GitHub fornisce già gli archivi sorgente.

| File | Funzione |
| --- | --- |
| `mappings.db` | SQLite runtime compatta |
| `mappings.db.zst` | Runtime compresso |
| `mappings-evidence.db.zst` | Archivio prove compresso |
| `mappings.tsv.zst` | Percorsi TSV diretti |
| `mappings.jsonl.zst` | Percorsi JSON Lines diretti |
| `manifest.json` | Schemi, fonti, conteggi e hash |
| `SHA256SUMS` | Checksum SHA-256 |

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

`source_provider` — Provider origine; `source_id` — ID origine; `target_provider` — Provider destinazione; `target_id` — ID destinazione; `confidence` — Affidabilità; `evidence_count` — Record di prova; `evidence_group_count` — Gruppi indipendenti; `max_weight` — Peso maggiore; `origin` — Provenienza

<a name="verifiche-e-sviluppo"></a>
<a name="section-13"></a>

<details>
<summary><strong>Verifiche e sviluppo</strong></summary>

La CI verifica test, formattazione, integrità SQLite, anchor, redirect, affidabilità, conflitti e pacchetti. Accompagnare nuovi importer con test.

```bash
python -m pip install -e .
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```

[Contratto d'identità](../docs/IDENTITY.md)

</details>

<a name="documentazione"></a>
<a name="section-14"></a>

## Documentazione

- [Identity and matching](../docs/IDENTITY.md)
- [Data licensing](../DATA_LICENSE.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
- [anime-db-bot](https://github.com/anime-db-project/anime-db-bot) · [anime-timestamp-db](https://github.com/anime-db-project/anime-timestamp-db)

<a name="licenza-e-attribuzioni"></a>
<a name="section-15"></a>

## Licenza e attribuzioni

Codice sotto Apache-2.0. I dati compilati includono contenuti di terzi con termini distinti, fra cui ODbL/DbCL e obblighi di attribuzione. Leggere entrambi i documenti prima della ridistribuzione. [Apache-2.0](../LICENSE) · [DATA_LICENSE.md](../DATA_LICENSE.md) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Le risorse delle fonti sono separate dagli URL dei titoli in `source_links` e `source_link_evidence`. Sono ammessi più siti, canali e API principali o aggiuntivi. `URLResolver.source_links(source, link_type=None, primary_only=False, language=None)` restituisce tipo, accesso e provenienza; `source_link_evidence(source)` restituisce le prove. Gli inviti pubblicati sono verificati manualmente. I dati automatici provengono dai domini osservati e dagli endpoint configurati, senza richieste aggiuntive né equivalenze di ID.

**Franchise e dati indipendenti.** Works (`mappings-works.db` con Registry) conserva franchise per fonte, relazioni tra titoli, ID di episodi, stagioni e materiali, nomi e risorse ufficiali. Una chiave `franchise:<provider>:<id>` non unisce titoli AMDB. `WorkResolver.relations_for_amdb(anchor)`, `franchises_for(provider, id)`, `franchise_members(key)`, `resources(provider, id)`, `names(provider, id)` e `unmatched(provider)` consentono la consultazione. Le corrispondenze di nomi e metadati sono solo candidati; una nuova associazione automatica richiede due riferimenti espliciti coerenti allo stesso gruppo AMDB esistente.

Il registro `amfr:` raggruppa le franchise solo quando coincidono almeno due titoli AMDB confermati e un nome esplicito, senza conflitti o franchise concorrenti della stessa fonte. Le chiavi native restano alias. La raccolta delle franchise AniLiberty è facoltativa: `MAPPINGS_ENABLE_ANILIBERTY_FRANCHISES_TITLES=1` e `MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED=1` solo dopo autorizzazione.

**Autorizzazione esplicita robots.txt.** Solo con il consenso del gestore per i percorsi di metadati definiti nel codice: `MAPPINGS_<SOURCE>_ROBOTS_PERMISSION_CONFIRMED=1`. Non occorre elencare i percorsi. Il permesso di raccolta resta necessario; restrizioni HTTP, autenticazione, quote e robots.txt non verificabili restano validi. Le vecchie variabili `*_ROBOTS_ALLOWED_PATHS` non sono più utilizzate.

AniList arricchisce gli ID noti in gruppi di massimo 50 tramite `id_in`. AniList e aniSearch conservano i risultati verificati in caso di errori temporanei con stato `partial`; non è un catalogo completo.
