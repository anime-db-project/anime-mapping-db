"""Keep every localized README's database facts in sync with published releases.

The generated section alone is managed; translators own the rest of each README.
Source of truth: the *current release* manifest, shipped runtime SQLite and
per-release local read-only lookup benchmark.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

BEGIN = "<!-- BEGIN AUTO-GENERATED DATABASE STATS -->"
END = "<!-- END AUTO-GENERATED DATABASE STATS -->"
REPO = "anime-db-project/anime-mapping-db"
LANGUAGES = ("en", "ru", "ja", "de", "es", "fr", "it")

# Stable explicit links are independent of translated heading slugs.
HARDWARE_NOTES = {
    "en": "Benchmark results depend on hardware (CPU, RAM and storage), operating system, SQLite/Python versions, cache state and concurrent load. These measurements describe the tested environment, not guaranteed performance.",
    "ru": "Результаты замеров зависят от оборудования (процессора, ОЗУ и накопителя), ОС, версий SQLite/Python, состояния кэша и текущей нагрузки. Это результаты конкретного тестового окружения, а не гарантированная скорость.",
    "ja": "ベンチマーク結果はハードウェア（CPU、メモリ、ストレージ）、OS、SQLite/Python のバージョン、キャッシュ状態、同時負荷に依存します。測定環境の結果であり、性能を保証するものではありません。",
    "de": "Benchmark-Ergebnisse hängen von Hardware (CPU, RAM und Speicher), Betriebssystem, SQLite-/Python-Versionen, Cache-Zustand und gleichzeitiger Last ab. Die Messwerte gelten für die Testumgebung und garantieren keine bestimmte Leistung.",
    "es": "Los resultados dependen del hardware (CPU, RAM y almacenamiento), sistema operativo, versiones de SQLite/Python, estado de la caché y carga simultánea. Son mediciones del entorno de prueba, no un rendimiento garantizado.",
    "fr": "Les résultats dépendent du matériel (CPU, RAM et stockage), du système d’exploitation, des versions de SQLite/Python, de l’état du cache et de la charge concurrente. Ces mesures décrivent l’environnement de test, sans garantir les performances.",
    "it": "I risultati dipendono dall’hardware (CPU, RAM e archiviazione), dal sistema operativo, dalle versioni di SQLite/Python, dallo stato della cache e dal carico concorrente. Le misurazioni descrivono l’ambiente di test, non prestazioni garantite.",
}
AMBIGUITY_TITLES = {
    "en": "Ambiguous mappings and scope differences",
    "ru": "Неоднозначные сопоставления и различия охвата",
    "ja": "曖昧な対応と範囲の違い",
    "de": "Mehrdeutige Zuordnungen und Umfangsunterschiede",
    "es": "Correspondencias ambiguas y diferencias de alcance",
    "fr": "Correspondances ambiguës et différences de portée",
    "it": "Corrispondenze ambigue e differenze di ambito",
}


def collapse_stats(section: str, locale: str) -> str:
    """Format the generated snapshot without changing any measured values."""
    from html import escape

    ambiguity = AMBIGUITY_WORDS[locale]["note"]
    bench = "### " + WORDS[locale]["bench"]
    snapshot = WORDS[locale]["snapshot"] + ":"
    start = section.index(ambiguity)
    performance = section.index(bench, start)
    end = section.index(snapshot, performance)
    prefix = section[:start].rstrip()
    scope = section[start:performance].strip()
    speed = section[performance + len(bench) : end].strip()

    def block(anchor, title, body):
        return f'<a name="{anchor}"></a>\n\n<details>\n<summary>{escape(title)}</summary>\n\n{body}\n\n</details>'

    return (
        prefix
        + "\n\n"
        + block("database-ambiguity", AMBIGUITY_TITLES[locale], scope)
        + "\n\n"
        + block(
            "database-performance",
            WORDS[locale]["bench"],
            speed + "\n\n" + HARDWARE_NOTES[locale],
        )
        + "\n\n"
        + section[end:]
    )


# Titles identify the older hand-maintained statistics block on first upgrade.
WORDS: dict[str, dict[str, str | list[str]]] = {
    "en": {
        "title": "Database at a glance",
        "sub": "This release contains **{identities} indexed AMDB identity groups**. This measures indexed identity groups, **not a verified count of distinct anime works**.",
        "metric": "Metric",
        "value": "Value",
        "labels": [
            "Indexed AMDB identity groups",
            "Provider ID namespaces",
            "Source datasets",
            "Accepted mapping edges",
            "Safe directed export routes",
            "Ambiguous mapping routes",
            "Source records",
            "Evidence relationships",
            "Runtime SQLite size",
            "Compressed SQLite size",
        ],
        "bench": "Local lookup performance",
        "bench_note": "Warm-cache, sequential, read-only MappingResolver calls against the released SQLite on {environment}. {sampled} IDs × {rounds} rounds. Not network/API latency.",
        "speed": [
            "Median lookup",
            "Mean lookup",
            "p95 lookup",
            "p99 lookup",
            "Sequential queries per second",
        ],
        "snapshot": "Release snapshot",
        "latest": "Current release manifest",
        "pending": "No measured benchmark was provided for this snapshot.",
    },
    "ru": {
        "title": "Статистика базы данных",
        "sub": "В этом релизе **{identities} проиндексированных AMDB-сущностей**. Это количество групп идентификаторов в базе, **а не подтверждённое число уникальных аниме**.",
        "metric": "Показатель",
        "value": "Значение",
        "labels": [
            "Индексированные группы идентификаторов AMDB",
            "Пространства внешних ID",
            "Наборы источников",
            "Подтверждённые связи ID",
            "Безопасные направленные маршруты",
            "Неоднозначные направления сопоставления",
            "Записи источников",
            "Evidence-связи",
            "Размер SQLite",
            "Размер сжатой SQLite",
        ],
        "bench": "Скорость локальных запросов",
        "bench_note": "Последовательные запросы MappingResolver к релизной SQLite с прогретым кэшем, {environment}. {sampled} ID × {rounds} повторения. Это не задержка сетевых API.",
        "speed": [
            "Медианная задержка",
            "Средняя задержка",
            "Задержка p95",
            "Задержка p99",
            "Последовательные запросы/с",
        ],
        "snapshot": "Снимок релиза",
        "latest": "Актуальный манифест",
        "pending": "Для этого снимка нет опубликованного результата замеров.",
    },
    "ja": {
        "title": "データベースの規模",
        "sub": "このリリースには **{identities}件の AMDB ID グループ**があります。これはデータベース上の識別子数であり、**重複のないアニメ作品数を証明する数値ではありません**。",
        "metric": "指標",
        "value": "値",
        "labels": [
            "インデックスされた AMDB ID グループ",
            "プロバイダー ID 空間",
            "入力データセット",
            "確認済みの対応エッジ",
            "安全な方向付き出力経路",
            "曖昧な対応経路",
            "元レコード",
            "証拠関係",
            "SQLite サイズ",
            "圧縮 SQLite サイズ",
        ],
        "bench": "ローカル検索速度",
        "bench_note": "リリース SQLite に対するキャッシュ済み MappingResolver の逐次読み取り、{environment}。{sampled} ID × {rounds} 回。ネットワーク API の遅延ではありません。",
        "speed": [
            "中央値",
            "平均",
            "p95",
            "p99",
            "逐次検索/秒",
        ],
        "snapshot": "リリース時点",
        "latest": "最新マニフェスト",
        "pending": "このスナップショットのベンチマークはありません。",
    },
    "de": {
        "title": "Datenbank in Zahlen",
        "sub": "Dieses Release enthält **{identities} indexierte AMDB-Identitätsgruppen**. Das ist eine Datenbankkennzahl, **keine verifizierte Anzahl unterschiedlicher Anime-Titel**.",
        "metric": "Kennzahl",
        "value": "Wert",
        "labels": [
            "Indexierte AMDB-Identitätsgruppen",
            "Provider-ID-Namensräume",
            "Quelldatensätze",
            "Akzeptierte Mapping-Kanten",
            "Sichere gerichtete Routen",
            "Mehrdeutige Zuordnungsrichtungen",
            "Quellrecords",
            "Evidenzbeziehungen",
            "SQLite-Größe",
            "Komprimierte SQLite-Größe",
        ],
        "bench": "Lokale Abfrageleistung",
        "bench_note": "Sequentielle MappingResolver-Lookups auf der Release-SQLite mit warmem Cache, {environment}. {sampled} IDs × {rounds} Runden; keine Netzwerklatenz.",
        "speed": [
            "Median",
            "Mittelwert",
            "p95",
            "p99",
            "Sequentielle Abfragen/s",
        ],
        "snapshot": "Release-Snapshot",
        "latest": "Aktuelles Manifest",
        "pending": "Für diesen Snapshot liegt kein Benchmark vor.",
    },
    "es": {
        "title": "La base de datos en cifras",
        "sub": "Esta versión contiene **{identities} grupos de identidades AMDB indexados**. Es una métrica interna del catálogo, **no un recuento verificado de títulos de anime únicos**.",
        "metric": "Indicador",
        "value": "Valor",
        "labels": [
            "Grupos de identidades AMDB indexados",
            "Espacios de ID",
            "Datasets de origen",
            "Relaciones aceptadas",
            "Rutas dirigidas seguras",
            "Rutas de correspondencia ambiguas",
            "Registros de origen",
            "Relaciones de evidencia",
            "Tamaño SQLite",
            "SQLite comprimido",
        ],
        "bench": "Velocidad de consulta local",
        "bench_note": "Consultas secuenciales MappingResolver con caché caliente sobre SQLite publicada, {environment}. {sampled} IDs × {rounds} rondas. No es latencia de red/API.",
        "speed": [
            "Mediana",
            "Media",
            "p95",
            "p99",
            "Consultas secuenciales/s",
        ],
        "snapshot": "Versión de referencia",
        "latest": "Manifiesto actual",
        "pending": "No existe un benchmark para esta instantánea.",
    },
    "fr": {
        "title": "La base en chiffres",
        "sub": "Cette version contient **{identities} groupes d'identités AMDB indexés**. Il s'agit d'une mesure de la base, **pas du nombre vérifié de titres d'anime distincts**.",
        "metric": "Indicateur",
        "value": "Valeur",
        "labels": [
            "Groupes d'identités AMDB indexés",
            "Espaces d'ID fournisseurs",
            "Jeux sources",
            "Liens acceptés",
            "Routes dirigées sûres",
            "Correspondances directionnelles ambiguës",
            "Enregistrements sources",
            "Relations de preuves",
            "Taille SQLite",
            "SQLite compressée",
        ],
        "bench": "Performance des recherches locales",
        "bench_note": "Appels séquentiels MappingResolver sur SQLite publiée avec cache chaud, {environment}. {sampled} IDs × {rounds} tours ; pas de latence réseau/API.",
        "speed": [
            "Médiane",
            "Moyenne",
            "p95",
            "p99",
            "Requêtes séquentielles/s",
        ],
        "snapshot": "Instantané de version",
        "latest": "Manifeste actuel",
        "pending": "Aucune mesure publiée pour cet instantané.",
    },
    "it": {
        "title": "Il database in numeri",
        "sub": "Questa versione contiene **{identities} gruppi di identità AMDB indicizzati**. È una misura del database, **non un conteggio verificato di titoli anime unici**.",
        "metric": "Indicatore",
        "value": "Valore",
        "labels": [
            "Gruppi di identità AMDB indicizzati",
            "Namespace di ID",
            "Dataset sorgenti",
            "Collegamenti accettati",
            "Percorsi diretti sicuri",
            "Percorsi di corrispondenza ambigui",
            "Record sorgenti",
            "Relazioni di prova",
            "Dimensione SQLite",
            "SQLite compresso",
        ],
        "bench": "Prestazioni di ricerca locale",
        "bench_note": "Query sequenziali MappingResolver con cache calda sul DB della release, {environment}. {sampled} ID × {rounds} round; non misura la latenza delle API.",
        "speed": [
            "Mediana",
            "Media",
            "p95",
            "p99",
            "Query sequenziali/s",
        ],
        "snapshot": "Snapshot della release",
        "latest": "Manifest attuale",
        "pending": "Nessun benchmark disponibile per questo snapshot.",
    },
}


# Labels for the two measured connection modes, translated for all README files.
SESSION_WORDS = {
    "en": (
        "Per call",
        "Open session",
        "Session setup and warmup excluded; identical results verified.",
        "Operation",
        "Median (ms)",
        "Title names",
        "Title search",
        "Search by language",
        "AMDB group",
    ),
    "ru": (
        "На каждый запрос",
        "Открытая сессия",
        "Открытие сессии и прогрев исключены; совпадение результатов проверено.",
        "Операция",
        "Медиана (мс)",
        "Названия",
        "Поиск названий",
        "Поиск по языку",
        "Группа AMDB",
    ),
    "ja": (
        "呼び出しごと",
        "接続再利用",
        "セッション開始とウォームアップを除外。結果の一致を確認済み。",
        "操作",
        "中央値 (ms)",
        "作品名",
        "作品名検索",
        "言語別検索",
        "AMDB グループ",
    ),
    "de": (
        "Pro Abfrage",
        "Offene Sitzung",
        "Sitzungsaufbau und Aufwärmen ausgeschlossen; identische Ergebnisse geprüft.",
        "Operation",
        "Median (ms)",
        "Titel",
        "Titelsuche",
        "Sprachfilter",
        "AMDB-Gruppe",
    ),
    "es": (
        "Por consulta",
        "Sesión abierta",
        "Se excluyen la apertura y el calentamiento; resultados idénticos verificados.",
        "Operación",
        "Mediana (ms)",
        "Títulos",
        "Búsqueda de títulos",
        "Búsqueda por idioma",
        "Grupo AMDB",
    ),
    "fr": (
        "Par requête",
        "Session ouverte",
        "Ouverture et préchauffage exclus ; résultats identiques vérifiés.",
        "Opération",
        "Médiane (ms)",
        "Titres",
        "Recherche de titres",
        "Recherche par langue",
        "Groupe AMDB",
    ),
    "it": (
        "Per query",
        "Sessione aperta",
        "Apertura e riscaldamento esclusi; risultati identici verificati.",
        "Operazione",
        "Mediana (ms)",
        "Titoli",
        "Ricerca titoli",
        "Ricerca per lingua",
        "Gruppo AMDB",
    ),
}


AMBIGUITY_WORDS = {
    "en": {
        "note": "An ambiguous route means one source ID has multiple accepted candidates in a "
        "target namespace, not that several unrelated titles are incorrectly mapped. "
        "Different series/season boundaries, split seasons, specials, episode ranges and "
        "compilations can legitimately cause such relations. Stale or inconsistent "
        "upstream mappings are also possible. Ambiguous automatic lookups remain blocked; "
        "the original evidence is retained.",
        "heading": "Documented scope differences",
        "affected": "Affected external IDs",
        "duplicates": "Duplicate (provider, ID) node keys",
        "errors": "Confirmed mapping errors: not established.",
        "method": "Specific categories require explicit scope evidence for every candidate in one "
        "dataset. They describe the structure of the mapping, not independently verified "
        "correctness.",
        "labels": {
            "series_scope": "Series / different seasons",
            "season_split": "Parts of one season",
            "special_scope": "Special / other episode buckets",
            "episode_scope": "Disjoint episode ranges",
            "movie_scope": "Disjoint movie episode ranges",
            "partial_scope": "Scope evidence present, reason not established",
            "unknown_scope": "No supported scope evidence",
        },
    },
    "ru": {
        "note": "Неоднозначное направление означает, что одному ID источника соответствуют "
        "несколько принятых кандидатов в другом пространстве ID, а не обязательно "
        "ошибочное сопоставление разных аниме. Частые причины — разные границы сериалов и "
        "сезонов, деление сезонов на части, спецвыпуски, диапазоны эпизодов и компиляции. "
        "Возможны также устаревшие или противоречивые данные источников. Автоматический "
        "выбор неоднозначных ID блокируется, исходные доказательства сохраняются.",
        "heading": "Причины неоднозначности по данным источников",
        "affected": "Затронутые внешние ID",
        "duplicates": "Дубли ключей (провайдер, ID)",
        "errors": "Число подтверждённых ошибок сопоставления не установлено.",
        "method": "Для конкретной категории необходимы явные доказательства уровня каждого "
        "кандидата в одном наборе данных. Категории описывают структуру сопоставления, "
        "но не гарантируют его правильность.",
        "labels": {
            "series_scope": "Сериал / разные сезоны",
            "season_split": "Части одного сезона",
            "special_scope": "Специальные и другие группы эпизодов",
            "episode_scope": "Непересекающиеся диапазоны эпизодов",
            "movie_scope": "Непересекающиеся диапазоны эпизодов фильма",
            "partial_scope": "Есть доказательства, причина не установлена",
            "unknown_scope": "Нет поддерживаемых доказательств уровня",
        },
    },
    "ja": {
        "note": "曖昧な経路とは、ある ID に対して別の ID "
        "空間に複数の採用済み候補があることを意味し、無関係な作品の誤対応を示すとは限りません。シリーズやシーズンの区分、分割シーズン、特別編、話数範囲、総集編の違いが原因となる場合があります。古い対応や入力データの不一致もあり得ます。曖昧な候補の自動選択は行わず、元の根拠を保持します。",
        "heading": "根拠に基づく区分の違い",
        "affected": "影響を受ける外部 ID",
        "duplicates": "重複する (プロバイダー, ID) キー",
        "errors": "確認済みの誤対応件数は未確定です。",
        "method": "具体的な分類には、単一のデータセットで全候補の明示的な区分情報が必要です。分類は対応の構造を示すものであり、正しさを独立に検証したものではありません。",
        "labels": {
            "series_scope": "シリーズ・異なるシーズン",
            "season_split": "同一シーズンの分割",
            "special_scope": "特別編・その他の話数区分",
            "episode_scope": "重複しない話数範囲",
            "movie_scope": "映画の重複しない話数範囲",
            "partial_scope": "根拠はあるが原因は未確定",
            "unknown_scope": "対応する区分の根拠なし",
        },
    },
    "de": {
        "note": "Eine mehrdeutige Richtung bedeutet, dass eine Quell-ID mehrere akzeptierte "
        "Kandidaten in einem Ziel-Namespace besitzt, nicht zwingend eine fehlerhafte "
        "Zuordnung verschiedener Werke. Häufige Ursachen sind unterschiedliche Serien- und "
        "Staffelgrenzen, geteilte Staffeln, Specials, Episodenbereiche und "
        "Zusammenfassungen. Auch veraltete oder widersprüchliche Quelldaten sind möglich. "
        "Eine automatische Auswahl bleibt gesperrt; die ursprünglichen Belege bleiben "
        "erhalten.",
        "heading": "Belegte Unterschiede der Zuordnungsebene",
        "affected": "Betroffene externe IDs",
        "duplicates": "Doppelte (Anbieter, ID)-Schlüssel",
        "errors": "Die Zahl bestätigter Zuordnungsfehler ist nicht ermittelt.",
        "method": "Eine konkrete Kategorie setzt explizite Belege für alle Kandidaten in einem "
        "Datensatz voraus. Sie beschreibt die Struktur der Zuordnung, nicht deren "
        "unabhängig geprüfte Richtigkeit.",
        "labels": {
            "series_scope": "Serie / verschiedene Staffeln",
            "season_split": "Teile derselben Staffel",
            "special_scope": "Specials / weitere Episodengruppen",
            "episode_scope": "Disjunkte Episodenbereiche",
            "movie_scope": "Disjunkte Film-Episodenbereiche",
            "partial_scope": "Belege vorhanden, Ursache nicht geklärt",
            "unknown_scope": "Keine unterstützten Belege zur Zuordnungsebene",
        },
    },
    "es": {
        "note": "Una ruta ambigua significa que un ID de origen tiene varios candidatos aceptados "
        "en un espacio de destino, no necesariamente que se hayan relacionado obras "
        "distintas por error. Son causas frecuentes los distintos límites de series y "
        "temporadas, las temporadas divididas, los especiales, los rangos de episodios y "
        "las recopilaciones. También puede haber datos de origen obsoletos o "
        "contradictorios. Se bloquea la selección automática y se conservan las pruebas "
        "originales.",
        "heading": "Diferencias de alcance documentadas",
        "affected": "IDs externos afectados",
        "duplicates": "Claves (proveedor, ID) duplicadas",
        "errors": "No se ha determinado el número de errores de correspondencia confirmados.",
        "method": "Una categoría concreta requiere pruebas explícitas para todos los candidatos en "
        "un conjunto de datos. Describe la estructura de la correspondencia, no su "
        "exactitud verificada de forma independiente.",
        "labels": {
            "series_scope": "Serie / distintas temporadas",
            "season_split": "Partes de una temporada",
            "special_scope": "Especiales / otros grupos de episodios",
            "episode_scope": "Rangos de episodios disjuntos",
            "movie_scope": "Rangos de episodios de película disjuntos",
            "partial_scope": "Hay pruebas, causa sin determinar",
            "unknown_scope": "Sin pruebas de alcance compatibles",
        },
    },
    "fr": {
        "note": "Une route ambiguë signifie qu'un ID source possède plusieurs candidats acceptés "
        "dans un espace cible, et non nécessairement que des œuvres distinctes sont "
        "associées par erreur. Les découpages différents des séries et saisons, les "
        "saisons divisées, les épisodes spéciaux, les plages d'épisodes et les "
        "compilations sont des causes fréquentes. Des données sources obsolètes ou "
        "contradictoires sont aussi possibles. La sélection automatique reste bloquée et "
        "les preuves originales sont conservées.",
        "heading": "Différences de périmètre documentées",
        "affected": "ID externes concernés",
        "duplicates": "Clés (fournisseur, ID) en double",
        "errors": "Le nombre d'erreurs de correspondance confirmées n'a pas été établi.",
        "method": "Une catégorie précise exige des preuves explicites pour tous les candidats dans "
        "un même jeu de données. Elle décrit la structure de la correspondance, pas son "
        "exactitude vérifiée indépendamment.",
        "labels": {
            "series_scope": "Série / saisons différentes",
            "season_split": "Parties d'une même saison",
            "special_scope": "Épisodes spéciaux / autres groupes",
            "episode_scope": "Plages d'épisodes disjointes",
            "movie_scope": "Plages d'épisodes de film disjointes",
            "partial_scope": "Preuves présentes, cause non établie",
            "unknown_scope": "Aucune preuve de périmètre prise en charge",
        },
    },
    "it": {
        "note": "Un percorso ambiguo indica che un ID sorgente ha più candidati accettati nello "
        "spazio di destinazione, non necessariamente un'associazione errata tra opere "
        "diverse. Cause frequenti sono i diversi confini di serie e stagioni, le stagioni "
        "divise, gli speciali, gli intervalli di episodi e le raccolte. Sono possibili "
        "anche dati sorgente obsoleti o contraddittori. La selezione automatica resta "
        "bloccata e le prove originali sono conservate.",
        "heading": "Differenze di ambito documentate",
        "affected": "ID esterni interessati",
        "duplicates": "Chiavi (fornitore, ID) duplicate",
        "errors": "Il numero di errori di corrispondenza confermati non è stato determinato.",
        "method": "Una categoria specifica richiede prove esplicite per tutti i candidati in un "
        "unico dataset. Descrive la struttura della corrispondenza, non la sua "
        "correttezza verificata in modo indipendente.",
        "labels": {
            "series_scope": "Serie / stagioni differenti",
            "season_split": "Parti della stessa stagione",
            "special_scope": "Speciali / altri gruppi di episodi",
            "episode_scope": "Intervalli di episodi disgiunti",
            "movie_scope": "Intervalli di episodi di film disgiunti",
            "partial_scope": "Prove presenti, causa non determinata",
            "unknown_scope": "Nessuna prova di ambito supportata",
        },
    },
}


def display_num(value: int) -> str:
    return f"{value:,}"


def mib(value: int) -> str:
    return f"{value / (1024 * 1024):,.1f} MiB"


def read_entities(path: Path) -> int:
    if not path.is_file():
        raise ValueError(f"Runtime database does not exist: {path}")
    with closing(
        sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    ) as db:
        count = int(db.execute("SELECT COUNT(*) FROM entities").fetchone()[0])
    if count <= 0:
        raise ValueError("Runtime database contains no AMDB entities")
    return count


def render_stats(
    manifest: dict[str, Any],
    entities: int,
    performance: dict[str, Any] | None,
    locale: str,
) -> str:
    t = WORDS[locale]
    tag = str(manifest.get("release_tag", ""))
    if not re.fullmatch(r"v[A-Za-z0-9_.-]+", tag):
        raise ValueError(f"Invalid release tag: {tag!r}")
    counts = manifest["counts"]
    providers = manifest["providers"]
    assets = manifest["assets"]
    rows = [
        entities,
        len(providers),
        counts["datasets"],
        counts["accepted_edges"],
        manifest["text_export"]["rows"],
        counts["conflicts"],
        counts["records"],
        counts["evidence"],
    ]
    metrics = [display_num(int(item)) for item in rows] + [
        mib(int(assets["runtime"]["size"])),
        mib(int(assets["runtime_zstd"]["size"])),
    ]
    lines = [
        BEGIN,
        f"## {t['title']}",
        "",
        t["sub"].format(identities=display_num(entities)),
        "",
        f"| {t['metric']} | {t['value']} |",
        "| --- | ---: |",
    ]
    lines.extend(
        f"| {label} | **{value}** |"
        for label, value in zip(t["labels"], metrics, strict=True)
    )
    a = AMBIGUITY_WORDS[locale]
    lines.extend(["", a["note"]])
    ambiguity = manifest.get("ambiguity")
    if ambiguity:
        if int(ambiguity["routes"]) != int(counts["conflicts"]):
            raise ValueError(
                "Ambiguity statistics do not match the release route count"
            )
        lines.extend(
            [
                "",
                f"{a['affected']}: **{display_num(ambiguity['affected_identifiers'])}**. "
                f"{a['duplicates']}: **{display_num(ambiguity['duplicate_node_ids'])}**. "
                + a["errors"],
            ]
        )
        if ambiguity.get("classification_available"):
            categories = ambiguity["categories"]
            if sum(categories.values()) != int(counts["conflicts"]):
                raise ValueError(
                    "Ambiguity categories do not sum to the release route count"
                )
            lines.extend(
                [
                    "",
                    f"### {a['heading']}",
                    "",
                    f"| {t['metric']} | {t['value']} |",
                    "| --- | ---: |",
                ]
            )
            for key, label in a["labels"].items():
                lines.append(
                    f"| {label} | **{display_num(int(categories.get(key, 0)))}** |"
                )
            lines.extend(["", a["method"]])
    lines.extend(["", f"### {t['bench']}", ""])
    if performance is None:
        lines.append(str(t["pending"]))
    else:
        if int(performance["database_bytes"]) != int(assets["runtime"]["size"]):
            raise ValueError("Benchmark file belongs to a different runtime asset")
        if performance.get("database_sha256") is not None and performance[
            "database_sha256"
        ] != assets["runtime"].get("sha256"):
            raise ValueError("Benchmark checksum belongs to a different runtime asset")
        if manifest.get("build_id") and not performance.get("database_sha256"):
            raise ValueError("New release benchmark must include its database checksum")
        label = t["speed"]
        vals = [
            f"{float(performance[k]):.3f} ms"
            for k in ("median_ms", "mean_ms", "p95_ms", "p99_ms")
        ]
        vals.append(display_num(round(float(performance["lookups_per_second"]))))
        session = performance.get("session")
        words = SESSION_WORDS[locale]
        if session is None:
            lines.extend([f"| {t['metric']} | {t['value']} |", "| --- | ---: |"])
            lines.extend(
                f"| {name} | **{value}** |"
                for name, value in zip(label, vals, strict=True)
            )
        else:
            session_vals = [
                f"{float(session[k]):.3f} ms"
                for k in ("median_ms", "mean_ms", "p95_ms", "p99_ms")
            ]
            session_vals.append(
                display_num(round(float(session["lookups_per_second"])))
            )
            lines.extend(
                [
                    f"| {t['metric']} | {words[0]} | {words[1]} |",
                    "| --- | ---: | ---: |",
                ]
            )
            lines.extend(
                f"| {name} | **{value}** | **{session_value}** |"
                for name, value, session_value in zip(
                    label, vals, session_vals, strict=True
                )
            )
            lines.extend(["", words[2]])
            operations = performance.get("operations", {})
            if operations:
                lines.extend(
                    [
                        "",
                        f"| {words[3]} — {words[4]} | {words[0]} | {words[1]} |",
                        "| --- | ---: | ---: |",
                    ]
                )
                for key, name in zip(
                    ("names", "search", "search_language", "anchor"),
                    words[5:],
                    strict=True,
                ):
                    if key in operations:
                        entry = operations[key]
                        lines.append(
                            f"| {name} | **{entry['median_ms']:.3f} ms** | **{entry['session']['median_ms']:.3f} ms** |"
                        )
        lines.extend(
            [
                "",
                t["bench_note"].format(
                    environment=performance.get("environment", "CPython / Linux"),
                    sampled=performance["sampled_ids"],
                    rounds=performance["rounds"],
                ),
            ]
        )
    date = str(manifest["built_at"]).split("T")[0]
    url = f"https://github.com/{REPO}/releases/tag/{tag}"
    latest = f"https://github.com/{REPO}/releases/latest/download/manifest.json"
    lines.extend(
        [
            "",
            f"{t['snapshot']}: **{date}**, [{tag}]({url}). [{t['latest']}]({latest}).",
            "",
            END,
            "",
        ]
    )
    return collapse_stats("\n".join(lines), locale)


def refresh_readmes(
    root: Path,
    manifest: dict[str, Any],
    runtime: Path,
    performance: dict[str, Any] | None,
    check: bool = False,
) -> list[str]:
    entities = read_entities(runtime)
    replacements: list[tuple[Path, str]] = []
    changed: list[str] = []
    for locale in LANGUAGES:
        path = root / ("README.md" if locale == "en" else f"docs/README.{locale}.md")
        current = path.read_text(encoding="utf-8")
        section = render_stats(manifest, entities, performance, locale)
        if BEGIN in current or END in current:
            if current.count(BEGIN) != 1 or current.count(END) != 1:
                raise ValueError(f"Broken generated block markers in {path}")
            start = current.index(BEGIN)
            finish = current.index(END, start) + len(END)
            # The block owns its trailing newline; avoid accumulating whitespace.
            updated = current[:start] + section.rstrip("\n") + current[finish:]
        else:
            title = str(WORDS[locale]["title"])
            pattern = re.compile(
                rf"^## {re.escape(title)}\n.*?(?=^## |\Z)", re.M | re.S
            )
            if len(pattern.findall(current)) != 1:
                raise ValueError(f"Statistics section missing or duplicated: {path}")
            updated = pattern.sub(lambda _: section + "\n", current, count=1)
        replacements.append((path, updated))
        if updated != current:
            changed.append(str(path.relative_to(root)))
    if not check:
        for path, updated in replacements:
            if path.read_text(encoding="utf-8") != updated:
                path.write_text(updated, encoding="utf-8")
    return changed


def main() -> int:
    p = argparse.ArgumentParser(
        description="Generate all seven mapping README statistics blocks"
    )
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--runtime", type=Path, required=True)
    p.add_argument("--performance", type=Path)
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    manifest = json.loads(a.manifest.read_text(encoding="utf-8"))
    perf = (
        json.loads(a.performance.read_text(encoding="utf-8")) if a.performance else None
    )
    changed = refresh_readmes(a.root, manifest, a.runtime, perf, check=a.check)
    print(
        f"README statistics: {len(changed)} changes ({', '.join(changed) or 'up to date'})"
    )
    return 1 if a.check and changed else 0


if __name__ == "__main__":
    raise SystemExit(main())
