> **Proyecto desarrollado con ayuda de IA.**

<p align="center">
  <a href="../README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <a href="README.de.md">Deutsch</a> · <strong>Español</strong> · <a href="README.fr.md">Français</a> · <a href="README.it.md">Italiano</a>
</p>

# anime-mapping-db

[![CI](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml)
[![Releases](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/release.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/releases)
[![Python](https://img.shields.io/badge/Python-3.11--3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license](https://img.shields.io/badge/Code-Apache%202.0-D22128.svg)](../LICENSE)
[![Data license](https://img.shields.io/badge/Data-Upstream%20terms-555555.svg)](../DATA_LICENSE.md)

Catálogo SQLite reutilizable de identificadores de anime de distintos servicios. Mantiene identidades AMDB estables, procedencia, títulos alternativos y relaciones ambiguas sin fusionarlos indiscriminadamente.

En las nuevas versiones, cada namespace corresponde a una fuente. `source_namespaces` registra las fuentes y `source_identifier_types` distingue el tipo de entidad y de ID (por ejemplo, `id` y `slug`). `typed_identifier_registry` y `typed_identifier_aliases` permiten consultas tipadas. Se conservan las claves del grafo y las consultas anteriores; los valores ambiguos no se resuelven automáticamente.

<a name="database-overview"></a>

<!-- BEGIN AUTO-GENERATED DATABASE STATS -->
## La base de datos en cifras

Esta versión contiene **35,201 grupos de identidades AMDB indexados**. Es una métrica interna del catálogo, **no un recuento verificado de títulos de anime únicos**.

| Indicador | Valor |
| --- | ---: |
| Grupos de identidades AMDB indexados | **35,201** |
| Espacios de ID | **73** |
| Datasets de origen | **58** |
| Relaciones aceptadas | **1,357,394** |
| Rutas dirigidas seguras | **2,644,980** |
| Rutas de correspondencia ambiguas | **23,345** |
| Registros de origen | **928,258** |
| Relaciones de evidencia | **2,482,509** |
| Tamaño SQLite | **210.2 MiB** |
| SQLite comprimido | **54.7 MiB** |

<a name="database-ambiguity"></a>

<details>
<summary>Correspondencias ambiguas y diferencias de alcance</summary>

Una ruta ambigua significa que un ID de origen tiene varios candidatos aceptados en un espacio de destino, no necesariamente que se hayan relacionado obras distintas por error. Son causas frecuentes los distintos límites de series y temporadas, las temporadas divididas, los especiales, los rangos de episodios y las recopilaciones. También puede haber datos de origen obsoletos o contradictorios. Se bloquea la selección automática y se conservan las pruebas originales.

IDs externos afectados: **12,396**. Claves (proveedor, ID) duplicadas: **0**. No se ha determinado el número de errores de correspondencia confirmados.

### Diferencias de alcance documentadas

| Indicador | Valor |
| --- | ---: |
| Serie / distintas temporadas | **7,872** |
| Partes de una temporada | **211** |
| Especiales / otros grupos de episodios | **716** |
| Rangos de episodios disjuntos | **104** |
| Rangos de episodios de película disjuntos | **0** |
| Hay pruebas, causa sin determinar | **7,017** |
| Sin pruebas de alcance compatibles | **7,425** |

Una categoría concreta requiere pruebas explícitas para todos los candidatos en un conjunto de datos. Describe la estructura de la correspondencia, no su exactitud verificada de forma independiente.

</details>

<a name="database-performance"></a>

<details>
<summary>Velocidad de consulta local</summary>

| Indicador | Por consulta | Sesión abierta |
| --- | ---: | ---: |
| Mediana | **1.210 ms** | **0.051 ms** |
| Media | **1.216 ms** | **0.055 ms** |
| p95 | **1.263 ms** | **0.085 ms** |
| p99 | **1.316 ms** | **0.110 ms** |
| Consultas secuenciales/s | **822** | **18,232** |

Se excluyen la apertura y el calentamiento; resultados idénticos verificados.

| Operación — Mediana (ms) | Por consulta | Sesión abierta |
| --- | ---: | ---: |
| Títulos | **1.104 ms** | **0.033 ms** |
| Búsqueda de títulos | **1.042 ms** | **0.031 ms** |
| Búsqueda por idioma | **1.056 ms** | **0.035 ms** |
| Grupo AMDB | **1.069 ms** | **0.034 ms** |

Consultas secuenciales MappingResolver con caché caliente sobre SQLite publicada, Linux / Python 3.12 / SQLite 3.46.1. 300 IDs × 2 rondas. No es latencia de red/API.

Los resultados dependen del hardware (CPU, RAM y almacenamiento), sistema operativo, versiones de SQLite/Python, estado de la caché y carga simultánea. Son mediciones del entorno de prueba, no un rendimiento garantizado.

</details>

Versión de referencia: **2026-12-08**, [v2026.12.08.70](https://github.com/anime-db-project/anime-mapping-db/releases/tag/v2026.12.08.70). [Manifiesto actual](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json).

<!-- END AUTO-GENERATED DATABASE STATS -->

<a id="start-here"></a>

**Primeros pasos.** Descarga la [SQLite publicada](https://github.com/anime-db-project/anime-mapping-db/releases/latest) y consulta los datos con resolver, SQL o exportaciones comprimidas TSV/JSONL. Los ID de distintos proveedores pueden representar temporadas con límites diferentes.

<a id="contents"></a>

<details>
<summary><strong>Índice y navegación</strong></summary>

Los datos principales siempre están visibles; abre solo los apartados que necesites.

- [Estadísticas de las bases de datos](#database-overview)
- [Enlaces principales](#start-here)
- **Usar el proyecto**
  - [Funciones](#section-01)
  - [Identidad y reglas de correspondencia](#section-02)
  - [Fuentes de datos](#section-03)
  - [Recopilación independiente de títulos y alias](#section-04)
  - [Datos de entrada y procedencia](#section-05)
  - [Diseño de las bases](#section-06)
  - [Inicio rápido](#section-07)
- **Modelo de datos y operaciones**
  - [Uso del resolver](#section-08)
  - [Formas de utilizar la base](#section-09)
  - [Confianza y conflictos](#section-10)
  - [Bases de datos y versiones](#section-11)
  - [Archivos de publicación e integración](#section-12)
  - [Validación y desarrollo](#section-13)
  - [Documentación](#section-14)
  - [Licencia y atribuciones](#section-15)

</details>

**Guías y referencia técnica.** Las instrucciones principales están abiertas; la referencia extensa se puede desplegar.

<a name="funciones"></a>
<a name="section-01"></a>

## Funciones

- IDs `amdb:<anchor_id>` estables entre compilaciones.
- Correspondencias con evidencia, confianza y resolución prudente de conflictos.
- Resolución directa sin recorridos arbitrarios del grafo.
- Bases separadas para ejecución y evidencias detalladas.
- Versiones con bases comprimidas, exportaciones de texto, manifiestos y sumas SHA-256.

<a name="identidad-y-reglas-de-correspondencia"></a>
<a name="section-02"></a>

## Identidad y reglas de correspondencia

Anime Mapping DB ofrece `amdb:<anchor_id>` como identidad estable y propia de cada anime, independiente de MAL, AniList y otros servicios. Se puede conservar entre compilaciones. `entity_id`, en cambio, es una clave SQLite interna válida solo para una compilación concreta.

Los IDs externos son nodos `(provider, external_id)`. Los nodos verificados pueden formar una entidad, pero dos IDs distintos del mismo proveedor no pueden confundirse como una misma obra. Los casos ambiguos quedan sin resolver.

Las recompilaciones conservan anchors existentes cuando identifican las mismas entidades. Las uniones legítimas crean redirecciones y las separaciones asignan nuevas claves sin reutilizar IDs retirados. Así pueden consultarse títulos desde otras bases entre versiones.

```text
(provider, external_id) ──accepted edge── (provider, external_id)
          \                         /
           \── stable amdb:<anchor_id> ──/
                   │
              anchor redirects
```

<a name="fuentes-de-datos"></a>
<a name="section-03"></a>

<details>
<summary><strong>Fuentes de datos</strong></summary>



</details>

<a name="recopilación-independiente-de-títulos-y-alias"></a>
<a name="section-04"></a>

<details>
<summary><strong>Recopilación independiente de títulos y alias</strong></summary>

Nuevos colectores de metadatos: An1me, AnimeZone, FrixySubs, AnimeXin, Anoboye, DonghuaStream, Lucifer Donghua, FRAnime, AnimeAV1, Latanime, MonosChinos, AnimeONE (distinto de AnimeOn) y Proxer. La recopilación y redistribución requieren `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1`; Proxer necesita el secreto `MAPPINGS_PROXER_API_KEY`. Animeyard y Voiranime son opcionales. AniZone usa la paginación pública Livewire verificada para IDs y títulos. Tsukuyomi admite ID propio, slug y referencias MAL explícitas, pero está desactivado por defecto porque robots.txt prohíbe /api/. Solo con autorización expresa para la API browse y redistribución, establezca ambas variables en 1. La excepción solo abarca browse; las restricciones específicas y denegaciones HTTP se respetan. Los colectores Telegram de temas de OnWave y nombres de archivos de Dublyazhnaya están desactivados por defecto y requieren permiso y autenticación explícitos. No recopilan medios ni datos de participantes. Véase la versión inglesa para la configuración.

**La recopilación de Proxer está suspendida indefinidamente** hasta que haya una nueva API y autorización confirmada. Se conservan el colector, los identificadores, enlaces y snapshots validados; las claves y variables no anulan la suspensión.

El [catálogo de Dublyazhnaya](https://dublyajnaya.studio/) proporciona nombres rusos de anime y donghua e identificadores de Kinopoisk en JSON público. No se asignan IDs propios del estudio; se excluyen dramas y programas. Permiso de recopilación y redistribución: `MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED=1`; opción: `MAPPINGS_ENABLE_DUBLYAZHNAYA_TITLES`.

- [AnimeOn](https://api.animeon.cloud/api/anime) — API nativa; identificadores, títulos y alias.
- [AllAnime](https://api.allanime.day/api) — GraphQL, API nativa; identificadores, títulos y alias.
- [MyAnimeList](https://myanimelist.net/apiconfig/references/api/v2) — REST, API nativa; identificadores, títulos y alias.
- [Shikimori](https://shikimori.io/api/graphql) — GraphQL, API nativa; identificadores, títulos y alias.
- [Kitsu](https://kitsu.io/api/edge/anime) — JSON:API, API nativa; identificadores, títulos y alias.
- [AniList](https://docs.anilist.co/guide/terms-of-use) — GraphQL, API nativa; identificadores, títulos y alias.
- [soruly/anilist-chinese](https://github.com/soruly/anilist-chinese) — Títulos y sinónimos chinos por ID de AniList (JSON, sin nuevas aristas).
- [AnimeGo](https://animego.me/anime) — Fichas públicas: ID numérico, slug, nombres, alias, URL y referencias explícitas. Sin promoción al grafo hasta la verificación en vivo.
- OnWave — Catálogo público, IDs propios, títulos y referencias explícitas a Shikimori. Lista completa y hasta 800 detalles diarios; solo referencias hasta verificar.
- AnimeVost — Sitemap público, IDs numéricos y slugs. Detalles con permiso separado; detener ante denegación. Sin inferir títulos de slugs.
- [Anixart](https://anixart-app.com) — Fichas públicas, ID numéricos, títulos y alias. Configura ID conocidos y autorizados en `MAPPINGS_ANIXART_RELEASE_IDS` (separados por comas) y confirma los permisos de recopilación y redistribución con `MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED=1`. Hasta 100 fichas al día; sin índice completo ni API móvil. Se asigna el ID solo a un grupo existente inequívoco con dos nombres normalizados exactos y el mismo año, formato y número total de episodios.
- BS.to — IDs de serie y temporada separados; género Anime explícito. Sin servidores alternativos; recopilación real sin verificar.

**Alcance de los datos.** La base de correspondencias conserva identificadores, títulos, formatos de obra (TV, Movie, OVA, etc.) atribuidos a sus fuentes, enlaces y relaciones. El año de estreno y el número total de episodios solo se usan para la recopilación y la comparación interna; no se publican en SQLite, módulos ni exportaciones. `WorkResolver.formats(provider, id)` devuelve los formatos por fuente; `WorkResolver.candidates(provider, id)` propone coincidencias de nombres, no correspondencias confirmadas. `WorkResolver.sequence_candidates(provider, id)` ordena hasta 100 candidatos por nombre y formato mediante precuelas y secuelas comunes sin conflictos y devuelve las pruebas originales. No modifica las correspondencias AMDB.


Confirma los derechos de recopilación y redistribución de cada fuente; los detalles de AnimeVost requieren una autorización adicional. `MAPPINGS_ONWAVE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_BSTO_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED=1`.

**La inferencia conserva las etiquetas de origen: title_name_language_claims ofrece source_language y language_basis. Los idiomas dudosos permanecen como und.**

Permisos: `MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEGO_TITLES_PERMISSION_CONFIRMED=1` (solo con la autorización correspondiente).
- [AniDB](https://anidb.net/api/anime-titles.xml.gz) — volcado oficial de títulos.
- [AniSearch](https://api.anisearch.com) — solo identificadores conocidos, por etapas.
- [IMDb](https://developer.imdb.com/non-commercial-datasets/) — `title.basics.tsv.gz`, `title.akas.tsv.gz`: volcados oficiales de títulos solo para identificadores IMDb de anime conocidos.
- [Kodik](https://kodik-api.com/list) — `/list`, `/translations/v2` (material ID, translation ID, title, type).

La recopilación masiva y la publicación requieren autorización (`MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1`). MAL necesita el secreto `MAPPINGS_MAL_CLIENT_ID`. AniList prohíbe la recopilación masiva sin permiso. Los adaptadores nuevos tienen pruebas unitarias; aún no se ha verificado una recopilación completa en vivo. `title_names`, `title_catalogue_ids`, `title_catalogue_references`, `title_languages` y `title_source_languages` conservan títulos, IDs, alias y cobertura lingüística sin depender de anime-db. La recopilación y las publicaciones se inician manualmente.


El generador combina entradas configuradas entre datasets directos y catálogos complementarios validados. Los datos complementarios no establecen identidades nuevas sin confirmación independiente. Las fuentes y licencias se documentan en el manifiesto.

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
- [anilifecommunity/media-index](https://github.com/anilifecommunity/media-index) — solo IDs faltantes de Bangumi, Kitsu y Simkl con dos anchors sin conflictos; se excluyen TVDB/TMDB. Se mantienen las condiciones de los datos de origen.
- [AniLiberty API](https://api.anilibria.app/api/docs/v1/) — IDs numéricos de lanzamientos con referencias explícitas a MAL/Shikimori; se excluyen correspondencias ambiguas.
- [notwindstone/MALToAnything](https://github.com/notwindstone/MALToAnything) — IDs históricos de SovetRomantica con referencias explícitas a Shikimori.
- [MALSync](https://github.com/MALSync/MALSync) — referencias MAL explícitas a temporadas de Crunchyroll y Netflix, sin desplazamientos de episodios. La recopilación diaria audita todos los adaptadores de anime en `malsync-inventory`, sin usar resultados esperados de pruebas como evidencia.
- [Anime365](https://github.com/ragedrugg/anime365) — IDs numéricos de series con referencias MAL explícitas.
- [Docchi](https://docchi.pl/) / [AnimeLib](https://animelib.org/) / ADKami — IDs de Docchi y AnimeLib; ADKami opcional mediante `MAPPINGS_ADKAMI_SNAPSHOT_URL`.
- [YummyAnime / Yani](https://api.yani.tv/swagger) — recopilador opcional, configurado por defecto; requiere permiso y token de aplicación (`MAPPINGS_ENABLE_YUMMYANI=1`, `MAPPINGS_YUMMYANI_APPLICATION_TOKEN`). La recopilación y publicación programadas están pausadas durante la ampliación de MALSync; los flujos manuales siguen disponibles. `MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED=1`.
- [Annict](https://annict.com/en/terms/api) — Catálogo Annict — referencias MAL explícitas, intervalo de 168 horas. Requiere el secreto `MAPPINGS_ANNICT_ACCESS_TOKEN` y permiso `MAPPINGS_ANNICT_PERMISSION_CONFIRMED=1`.
- [animap.id](https://animap.id/docs/map) — exportación de IDs en una solicitud cada 48 horas; solo IDs faltantes con dos anclas confirmadas.
- [athanasso/anime-offline-database](https://github.com/athanasso/anime-offline-database) — exportación semanal ODbL-1.0; correspondencias derivadas, no votos independientes.
- [rensetsu/db.rensetsu.public-dump (SilverYasha)](https://github.com/rensetsu/db.rensetsu.public-dump)

`amdb:<anchor_id>` identifica un título de forma estable. Los IDs externos son alias respaldados por evidencia; el `entity_id` interno solo vale para la compilación. No se eligen automáticamente relaciones ambiguas. [Identity contract](../docs/IDENTITY.md).

</details>

<a name="datos-de-entrada-y-procedencia"></a>
<a name="section-05"></a>

<details>
<summary><strong>Datos de entrada y procedencia</strong></summary>

El generador importa datasets públicos, registra evidencia de origen y después materializa el grafo runtime. Cada observación mantiene una fuente y un grupo de evidencia, impidiendo contar espejos como confirmaciones independientes.

Las fuentes directas aportan aristas verificables. AnimeAPI, AnimeAggregations, las referencias de AnimeThemes y Wikidata multi-ID solo complementan entidades tras validar al menos dos anchors existentes sin conflictos. Así se evitan uniones entre adaptaciones, temporadas y franquicias.

Las URLs, hashes y versiones de origen constan en el manifiesto. La configuración está en `anime_mapping_db/config.py`. Las consultas utilizan SQLite local y no requieren REST externos.

```text
1. Obtener datasets públicos
2. Agrupar evidencias por procedencia
3. Evaluar relaciones directas
4. Resolver conflictos y asignar IDs estables
5. Auditar, compactar y publicar
```

</details>

<a name="diseño-de-las-bases"></a>
<a name="section-06"></a>

<details>
<summary><strong>Diseño de las bases</strong></summary>

La base compacta `mappings.db` almacena nodos, relaciones, conflictos dirigidos, entidades estables, redirecciones y excepciones manuales. Está optimizada para consultas directas mediante índices, no recorridos arbitrarios del grafo.

`mappings-evidence.db` conserva fuentes, observaciones y grupos de evidencia que justifican las relaciones. Los consumidores que solo necesitan convertir IDs pueden omitirla. Ambas bases pasan pruebas antes de publicarse.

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

<a name="inicio-rápido"></a>
<a name="section-07"></a>

## Inicio rápido

Python 3.11+:

```bash
git clone https://github.com/anime-db-project/anime-mapping-db.git
cd anime-mapping-db
python -m pip install -e .
python -m anime_mapping_db build --force
python -m anime_mapping_db status
```

<a name="uso-del-resolver"></a>
<a name="section-08"></a>

## Uso del resolver

Una consulta recibe namespace e ID externo y devuelve objetivos directos aceptados y no ambiguos. El mismo número en MAL y AniList no demuestra identidad sin una relación verificada.

Use el resolver Python o SQLite. Las entidades y anchors contienen los IDs estables; no sustituya el resolver conservador por consultas recursivas sin límites.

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

<a name="formas-de-utilizar-la-base"></a>
<a name="section-09"></a>

## Formas de utilizar la base

Los archivos publicados se pueden consultar sin ejecutar el generador ni obtener claves API. Elija la integración adecuada:

- **Integración Python.** `MappingResolver` para relacionar IDs en bots, sitios y catálogos.
- **SQLite directamente.** Lectura local desde Python, Rust, Go, Node.js y otros lenguajes.
- **ETL y analítica.** Importar rutas TSV/JSONL en motores, buscadores y procesos de datos.
- **Identificador común.** Guardar `amdb:<anchor_id>` y relacionar títulos con otros proyectos.
- **Revisión de pruebas.** Abrir la base de evidencia para investigar relaciones dudosas.

Descargue el SQLite publicado sin compilar:

```bash
curl -fL -o mappings.db \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db
```

Instale el paquete Python del repositorio (`python -m pip install -e .`) para usar `MappingResolver`:

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("mappings.db")
if resolver.available:
    matches = resolver.resolve({"mal": "1"})
    print(matches)  # Verified, direct and conflict-safe provider IDs
```

Ejemplo de ID AMDB y sus IDs de proveedores con `sqlite3` integrado en Python:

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

Este SQL presenta **miembros de la entidad AMDB**, no las rutas directas estrictamente filtradas. Para resolver relaciones directas sin conflictos, use `MappingResolver.resolve()` y guarde `anchor_id` en vez de `entity_id`.

Los archivos TSV/JSONL se descomprimen con `zstd`; el esquema está en la sección de publicaciones.

```bash
curl -fL -o mappings.tsv.zst \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.tsv.zst
zstd -dc mappings.tsv.zst | head -n 5
```

Al integrar Timestamp DB, use releases compatibles y valide manifest y SHA-256.

<a name="confianza-y-conflictos"></a>
<a name="section-10"></a>

<details>
<summary><strong>Confianza y conflictos</strong></summary>

La confianza combina el peso más alto de la fuente, grupos de evidencia independientes y observaciones de apoyo. Una fuente suficientemente fiable o dos grupos independientes permiten aceptar una relación. Los candidatos débiles no aparecen en la resolución habitual.

Los conflictos son direccionales: `A → B` puede ser ambiguo mientras la dirección inversa es segura. Las excepciones manuales aceptan o rechazan relaciones con historial auditable; revíselas porque pueden afectar a otros consumidores.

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

<a name="bases-de-datos-y-versiones"></a>
<a name="section-11"></a>

## Bases de datos y versiones

Para integraciones, descargue `mappings.db.zst` y `manifest.json` de la última versión. `mappings-evidence.db.zst` conserva evidencia; `mappings.tsv.zst` y `mappings.jsonl.zst` son exportaciones portables. La publicación programada depende de cambios en las fuentes.

- [Latest release](https://github.com/anime-db-project/anime-mapping-db/releases/latest)
- [Runtime database (zstd)](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db.zst)
- [Release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json)

```text
data/mappings/mappings.db
data/mappings/mappings-evidence.db
```

<a name="archivos-de-publicación-e-integración"></a>
<a name="section-12"></a>

## Archivos de publicación e integración

Los lanzamientos contienen las bases runtime y de evidencia, compresión zstd, exportaciones textuales portables, manifiesto y SHA-256. Los textos son rutas dirigidas y filtradas, no aristas sin verificar.

`manifest.json` es la referencia para versiones de esquema, tamaños, orígenes, hashes, cifras y fingerprints. Cambian entre builds; evite usar números fijos de README como cobertura actual. Compruebe las sumas tras descargar.

La publicación se ejecuta tras cambios de código, por calendario, por tags o manualmente. Si no cambia la huella de las fuentes, una ejecución programada puede no publicar. GitHub genera los archivos de código fuente.

| Archivo | Función |
| --- | --- |
| `mappings.db` | SQLite compacta para consultas |
| `mappings.db.zst` | Base runtime comprimida |
| `mappings-evidence.db.zst` | Evidencia comprimida |
| `mappings.tsv.zst` | Rutas dirigidas TSV |
| `mappings.jsonl.zst` | Rutas dirigidas JSON Lines |
| `manifest.json` | Esquemas, fuentes, cifras y hashes |
| `SHA256SUMS` | Sumas SHA-256 |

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

`source_provider` — Proveedor inicial; `source_id` — ID inicial; `target_provider` — Proveedor destino; `target_id` — ID destino; `confidence` — Confianza; `evidence_count` — Registros de evidencia; `evidence_group_count` — Grupos independientes; `max_weight` — Peso máximo; `origin` — Procedencia

<a name="validación-y-desarrollo"></a>
<a name="section-13"></a>

<details>
<summary><strong>Validación y desarrollo</strong></summary>

CI comprueba pruebas, formato, integridad SQLite, anchors, redirecciones, confianza, conflictos y artefactos de release. Acompañe cada importador nuevo con pruebas.

```bash
python -m pip install -e .
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```

[Contrato de identidad](../docs/IDENTITY.md)

</details>

<a name="documentación"></a>
<a name="section-14"></a>

## Documentación

- [Identity and matching](../docs/IDENTITY.md)
- [Data licensing](../DATA_LICENSE.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
- [anime-db-bot](https://github.com/anime-db-project/anime-db-bot) · [anime-timestamp-db](https://github.com/anime-db-project/anime-timestamp-db)

<a name="licencia-y-atribuciones"></a>
<a name="section-15"></a>

## Licencia y atribuciones

Código bajo Apache-2.0. La base compilada contiene datos sujetos a términos externos, incluidos ODbL/DbCL y obligaciones de atribución. Lea ambos documentos antes de redistribuir. [Apache-2.0](../LICENSE) · [DATA_LICENSE.md](../DATA_LICENSE.md) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Los recursos de cada fuente se almacenan aparte de las URL de títulos en `source_links` y `source_link_evidence`. Se admiten varios sitios, canales y API principales o adicionales. `URLResolver.source_links(source, link_type=None, primary_only=False, language=None)` devuelve el tipo, acceso y procedencia; `source_link_evidence(source)` devuelve las pruebas. Las invitaciones publicadas se revisan manualmente. Los datos automáticos proceden de dominios observados y puntos de acceso configurados, sin peticiones adicionales ni equivalencias de ID.

**Franquicias y datos independientes.** Works (`mappings-works.db` junto con Registry) contiene franquicias por fuente, relaciones entre títulos, IDs de episodios, temporadas y materiales, nombres y recursos oficiales. Una clave `franchise:<provider>:<id>` no fusiona títulos AMDB. `WorkResolver.relations_for_amdb(anchor)`, `franchises_for(provider, id)`, `franchise_members(key)`, `resources(provider, id)`, `names(provider, id)` y `unmatched(provider)` consultan estos datos. Las coincidencias de nombres y metadatos son solo candidatos; la incorporación automática requiere dos referencias explícitas coherentes al mismo grupo AMDB existente.

El registro `amfr:` agrupa franquicias solo con los mismos dos o más títulos AMDB confirmados y un nombre explícito común, sin conflictos ni franquicias competidoras de la misma fuente. Las claves nativas siguen siendo alias. La recopilación de franquicias AniLiberty es opcional: `MAPPINGS_ENABLE_ANILIBERTY_FRANCHISES_TITLES=1` y `MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED=1` solo con autorización.

**Permiso explícito de robots.txt.** Solo con autorización del operador para las rutas de metadatos definidas en el código: configura `MAPPINGS_<SOURCE>_ROBOTS_PERMISSION_CONFIRMED=1`. No es necesario enumerar las rutas. Se mantiene el permiso de recopilación existente; no se omiten restricciones HTTP, autenticación, cuotas ni robots.txt no verificable. Las variables antiguas `*_ROBOTS_ALLOWED_PATHS` ya no se usan.

AniList enriquece IDs conocidos en lotes de hasta 50 mediante `id_in`. AniList y aniSearch conservan los resultados verificados ante errores temporales con estado `partial`; no es un catálogo completo.
