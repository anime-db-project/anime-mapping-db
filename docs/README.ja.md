> **AI の支援を受けて開発されたプロジェクトです。**

<p align="center">
  <a href="../README.md">English</a> · <a href="README.ru.md">Русский</a> · <strong>日本語</strong> · <a href="README.de.md">Deutsch</a> · <a href="README.es.md">Español</a> · <a href="README.fr.md">Français</a> · <a href="README.it.md">Italiano</a>
</p>

# anime-mapping-db

[![CI](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/ci.yml)
[![Releases](https://github.com/anime-db-project/anime-mapping-db/actions/workflows/release.yml/badge.svg)](https://github.com/anime-db-project/anime-mapping-db/releases)
[![Python](https://img.shields.io/badge/Python-3.11--3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license](https://img.shields.io/badge/Code-Apache%202.0-D22128.svg)](../LICENSE)
[![Data license](https://img.shields.io/badge/Data-Upstream%20terms-555555.svg)](../DATA_LICENSE.md)

サービス間のアニメ ID を関連付ける、根拠を追跡可能な SQLite データベース。安定した AMDB ID、元 ID、別名、曖昧な対応を区別して保持します。

新しいリリースでは、各ソースに一つの名前空間を割り当てます。`source_namespaces` はソースを、`source_identifier_types` はエンティティと ID の種類（`id`、`slug` など）を管理します。`typed_identifier_registry` と `typed_identifier_aliases` で型付き検索ができます。従来のグラフキーと検索方法は互換性のために維持され、曖昧な値は自動解決されません。

<a name="database-overview"></a>

<!-- BEGIN AUTO-GENERATED DATABASE STATS -->
## データベースの規模

このリリースには **35,201件の AMDB ID グループ**があります。これはデータベース上の識別子数であり、**重複のないアニメ作品数を証明する数値ではありません**。

| 指標 | 値 |
| --- | ---: |
| インデックスされた AMDB ID グループ | **35,201** |
| プロバイダー ID 空間 | **73** |
| 入力データセット | **58** |
| 確認済みの対応エッジ | **1,357,394** |
| 安全な方向付き出力経路 | **2,644,980** |
| 曖昧な対応経路 | **23,345** |
| 元レコード | **928,258** |
| 証拠関係 | **2,482,509** |
| SQLite サイズ | **210.2 MiB** |
| 圧縮 SQLite サイズ | **54.7 MiB** |

<a name="database-ambiguity"></a>

<details>
<summary>曖昧な対応と範囲の違い</summary>

曖昧な経路とは、ある ID に対して別の ID 空間に複数の採用済み候補があることを意味し、無関係な作品の誤対応を示すとは限りません。シリーズやシーズンの区分、分割シーズン、特別編、話数範囲、総集編の違いが原因となる場合があります。古い対応や入力データの不一致もあり得ます。曖昧な候補の自動選択は行わず、元の根拠を保持します。

影響を受ける外部 ID: **12,396**. 重複する (プロバイダー, ID) キー: **0**. 確認済みの誤対応件数は未確定です。

### 根拠に基づく区分の違い

| 指標 | 値 |
| --- | ---: |
| シリーズ・異なるシーズン | **7,872** |
| 同一シーズンの分割 | **211** |
| 特別編・その他の話数区分 | **716** |
| 重複しない話数範囲 | **104** |
| 映画の重複しない話数範囲 | **0** |
| 根拠はあるが原因は未確定 | **7,017** |
| 対応する区分の根拠なし | **7,425** |

具体的な分類には、単一のデータセットで全候補の明示的な区分情報が必要です。分類は対応の構造を示すものであり、正しさを独立に検証したものではありません。

</details>

<a name="database-performance"></a>

<details>
<summary>ローカル検索速度</summary>

| 指標 | 呼び出しごと | 接続再利用 |
| --- | ---: | ---: |
| 中央値 | **1.210 ms** | **0.051 ms** |
| 平均 | **1.216 ms** | **0.055 ms** |
| p95 | **1.263 ms** | **0.085 ms** |
| p99 | **1.316 ms** | **0.110 ms** |
| 逐次検索/秒 | **822** | **18,232** |

セッション開始とウォームアップを除外。結果の一致を確認済み。

| 操作 — 中央値 (ms) | 呼び出しごと | 接続再利用 |
| --- | ---: | ---: |
| 作品名 | **1.104 ms** | **0.033 ms** |
| 作品名検索 | **1.042 ms** | **0.031 ms** |
| 言語別検索 | **1.056 ms** | **0.035 ms** |
| AMDB グループ | **1.069 ms** | **0.034 ms** |

リリース SQLite に対するキャッシュ済み MappingResolver の逐次読み取り、Linux / Python 3.12 / SQLite 3.46.1。300 ID × 2 回。ネットワーク API の遅延ではありません。

ベンチマーク結果はハードウェア（CPU、メモリ、ストレージ）、OS、SQLite/Python のバージョン、キャッシュ状態、同時負荷に依存します。測定環境の結果であり、性能を保証するものではありません。

</details>

リリース時点: **2026-12-08**, [v2026.12.08.70](https://github.com/anime-db-project/anime-mapping-db/releases/tag/v2026.12.08.70). [最新マニフェスト](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json).

<!-- END AUTO-GENERATED DATABASE STATS -->

<a id="start-here"></a>

**はじめに.** [SQLite の最新版](https://github.com/anime-db-project/anime-mapping-db/releases/latest)を取得し、resolver、SQL、圧縮 TSV/JSONL を利用できます。異なる提供元の ID が必ずしも同じシーズン範囲を示すとは限りません。

<a id="contents"></a>

<details>
<summary><strong>目次とナビゲーション</strong></summary>

主要な統計は常に表示されます。詳細は必要な項目だけ開いてください。

- [データベースの統計](#database-overview)
- [クイックリンク](#start-here)
- **利用を始める**
  - [主な機能](#section-01)
  - [作品 ID と対応規則](#section-02)
  - [データソース](#section-03)
  - [タイトルと別名の独立した収集](#section-04)
  - [入力データと出典](#section-05)
  - [データベース設計](#section-06)
  - [クイックスタート](#section-07)
- **データと運用**
  - [リゾルバーの利用](#section-08)
  - [データベースの利用方法](#section-09)
  - [信頼度と競合](#section-10)
  - [データベースとリリース](#section-11)
  - [リリースと導入](#section-12)
  - [検証と開発](#section-13)
  - [ドキュメント](#section-14)
  - [ライセンスと出典](#section-15)

</details>

**利用ガイドと技術資料.** 主要な案内はそのまま表示します。詳しい参考資料は必要に応じて開けます。

<a name="主な機能"></a>
<a name="section-01"></a>

## 主な機能

- ビルドをまたいで維持される `amdb:<anchor_id>`。
- 根拠と信頼度を記録した複数サービスの ID 対応。
- 曖昧な関係を無理につながない直接参照型リゾルバー。
- 実行用の軽量 DB と検証・出典用 DB の分離。
- 圧縮 DB、テキスト出力、マニフェスト、チェックサムを含む GitHub Releases。

<a name="作品-id-と対応規則"></a>
<a name="section-02"></a>

## 作品 ID と対応規則

Anime Mapping DB は外部サービスに依存しない安定した作品 ID `amdb:<anchor_id>` を提供します。これは再ビルド後も保持できます。一方、SQLite の `entity_id` はビルドごとの内部キーであり、公開 ID として保存してはいけません。

外部 ID は `(provider, external_id)` のノードです。確認できたノードは同一作品に属しますが、同一プロバイダーの異なる二つの ID を一つに潰しません。根拠が曖昧な場合や方向付き競合がある場合は推測せず未解決のままにします。

再ビルドでは同じ作品の anchor を保持します。正当な統合では代表 ID とリダイレクトを残し、分割では新しい ID を割り当てます。廃止した ID を無関係な作品に再利用しません。関連データベースの参照の安定性を守るためです。

```text
(provider, external_id) ──accepted edge── (provider, external_id)
          \                         /
           \── stable amdb:<anchor_id> ──/
                   │
              anchor redirects
```

<a name="データソース"></a>
<a name="section-03"></a>

<details>
<summary><strong>データソース</strong></summary>



</details>

<a name="タイトルと別名の独立した収集"></a>
<a name="section-04"></a>

<details>
<summary><strong>タイトルと別名の独立した収集</strong></summary>

追加のメタデータコレクター: An1me、AnimeZone、FrixySubs、AnimeXin、Anoboye、DonghuaStream、Lucifer Donghua、FRAnime、AnimeAV1、Latanime、MonosChinos、AnimeONE（AnimeOn とは別）、Proxer。収集と再配布には `MAPPINGS_<SOURCE>_TITLES_PERMISSION_CONFIRMED=1` が必要です。Proxer は Secret `MAPPINGS_PROXER_API_KEY` を使用します。Animeyard と Voiranime は任意です。AniZone は公開 Livewire カタログのページングを利用し、ID と名称を取得します。Tsukuyomi は独自 ID、slug、明示的な MAL 参照に対応しますが、robots.txt が /api/ を禁止するため既定で無効です。提供者から browse API の収集と再配布を明示的に許可された場合に限り、両方の変数を 1 に設定します。例外は browse のみで、個別の制限と HTTP 拒否は遵守します。OnWave のフォーラムトピックと Dublyazhnaya のファイル名由来の Telegram メタデータは明示的な許可と認証がある場合のみ有効です。メディアや参加者情報は収集しません。設定の詳細は英語版を参照してください。

**Proxer の収集は新 API と正式な許可が確認できるまで無期限に停止します。** コレクター、ID 名前空間、リンク、検証済みスナップショットは保持され、API キーや環境変数で停止を解除することはできません。

[Dublyazhnaya の公式作品一覧](https://dublyajnaya.studio/) の公開 JSON からアニメ・中国アニメのロシア語タイトルと Kinopoisk ID を取得します。スタジオ固有 ID は付与せず、ドラマ・番組は除外します。収集・再配布の許可には `MAPPINGS_DUBLYAZHNAYA_TITLES_PERMISSION_CONFIRMED=1` を使用し、任意の切替は `MAPPINGS_ENABLE_DUBLYAZHNAYA_TITLES` です。

- [AnimeOn](https://api.animeon.cloud/api/anime) — ネイティブ API：ID、タイトル、別名.
- [AllAnime](https://api.allanime.day/api) — GraphQL, ネイティブ API：ID、タイトル、別名.
- [MyAnimeList](https://myanimelist.net/apiconfig/references/api/v2) — REST, ネイティブ API：ID、タイトル、別名.
- [Shikimori](https://shikimori.io/api/graphql) — GraphQL, ネイティブ API：ID、タイトル、別名.
- [Kitsu](https://kitsu.io/api/edge/anime) — JSON:API, ネイティブ API：ID、タイトル、別名.
- [AniList](https://docs.anilist.co/guide/terms-of-use) — GraphQL, ネイティブ API：ID、タイトル、別名.
- [soruly/anilist-chinese](https://github.com/soruly/anilist-chinese) — AniList ID に対応する中国語タイトルと別名（JSON、対応関係は追加しない）。
- [AnimeGo](https://animego.me/anime) — 公開作品ページの数値 ID、slug、タイトル、別名、URL、明示された外部参照のみ。実データ確認まではグラフに追加しない。
- OnWave — 公開カタログの ID、タイトル、明示された Shikimori 参照。全一覧と毎日最大800件の詳細、検証までは参照のみ。
- AnimeVost — 公開サイトマップの数値 ID と slug。詳細には別途許可が必要。拒否時に停止し、slug から名称を推測しない。
- [Anixart](https://anixart-app.com) — 公開作品ページ、数値 ID、作品名、別名。許可済みの既知 ID を `MAPPINGS_ANIXART_RELEASE_IDS` にカンマ区切りで指定し、収集・再配布の許可を `MAPPINGS_ANIXART_TITLES_PERMISSION_CONFIRMED=1` で確認してください。1 日最大 100 件。全件索引やモバイル API は使用しません。正規化した異なる 2 名称と年、形式、総話数が一致する唯一の既存グループにのみ ID を追加します。
- BS.to — シリーズとシーズンの ID を分離し、Anime ジャンルを確認。別ホストに切り替えず、実収集は未確認。

**データの範囲。** マッピングデータベースには ID、タイトル、出典ごとの作品形式（TV、Movie、OVA など）、リンク、関連情報を収録します。公開年と総エピソード数は収集および内部照合にのみ使用し、公開 SQLite、モジュール、エクスポートには含めません。`WorkResolver.formats(provider, id)` は出典ごとの形式を返し、`WorkResolver.candidates(provider, id)` はタイトルの一致候補を返しますが、確定した対応関係ではありません。 `WorkResolver.sequence_candidates(provider, id)` は最大100件のタイトル・形式の候補を、競合のない共通の前日譚や続編に基づいて順位付けし、元の関係の根拠を返します。AMDB の対応関係は変更しません。


各ソースの収集・再配布の許可を確認する必要があり、AnimeVost の詳細収集には追加の許可が必要。 `MAPPINGS_ONWAVE_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_BSTO_TITLES_PERMISSION_CONFIRMED=1`, `MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED=1`.

**言語推定は元の言語を保持する。title_name_language_claims の source_language と language_basis を参照。曖昧な言語は und のまま。**

許可設定：`MAPPINGS_SORULY_CHINESE_TITLES_PERMISSION_CONFIRMED=1`、`MAPPINGS_ANIMEGO_TITLES_PERMISSION_CONFIRMED=1`（必要な許可がある場合のみ）。
- [AniDB](https://anidb.net/api/anime-titles.xml.gz) — 公式タイトルダンプ.
- [AniSearch](https://api.anisearch.com) — 既知の ID のみ段階的に収集.
- [IMDb](https://developer.imdb.com/non-commercial-datasets/) — `title.basics.tsv.gz`, `title.akas.tsv.gz`: 既知のアニメ関連 IMDb ID に限定した公式タイトルダンプ.
- [Kodik](https://kodik-api.com/list) — `/list`, `/translations/v2` (material ID, translation ID, title, type).

大量収集と公開には適切な許可（`MAPPINGS_<PROVIDER>_TITLES_PERMISSION_CONFIRMED=1`）が必要です。MAL には Secret `MAPPINGS_MAL_CLIENT_ID` が必要です。AniList は許可のない大量収集を禁止しています。新しいアダプターは単体テスト済みですが、実際の全件収集は未検証です。`title_names`、`title_catalogue_ids`、`title_catalogue_references`、`title_languages`、`title_source_languages` は anime-db に依存せず、タイトル、ID、別名、言語の範囲を管理します。収集とリリースは手動で実行します。


ビルダーは直接対応表と検証済み補助カタログを含む 設定された入力を統合します。補助データだけで新しい作品同一性を作ることはありません。入力と利用条件はリリースのマニフェストに記録されます。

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
- [anilifecommunity/media-index](https://github.com/anilifecommunity/media-index) — 矛盾のない二つの既存 anchor で検証した未登録の Bangumi、Kitsu、Simkl ID のみを補完します。TVDB/TMDB は対象外です。元データの利用条件が適用されます。
- [AniLiberty API](https://api.anilibria.app/api/docs/v1/) — 明示された MAL/Shikimori ID による数値リリース ID の補完。曖昧な対応は除外します。
- [notwindstone/MALToAnything](https://github.com/notwindstone/MALToAnything) — 明示的な Shikimori ID による SovetRomantica の過去の対応データ。
- [MALSync](https://github.com/MALSync/MALSync) — Crunchyroll と Netflix の明示的な MAL シーズン対応。エピソードのオフセットは除外。 毎日の収集は全アニメアダプターを `malsync-inventory` に記録します。テストの期待値は対応の根拠にしません。
- [Anime365](https://github.com/ragedrugg/anime365) — 明示的な MAL 参照を持つ数値のシリーズ ID。
- [Docchi](https://docchi.pl/) / [AnimeLib](https://animelib.org/) / ADKami — Docchi と AnimeLib の ID。ADKami は `MAPPINGS_ADKAMI_SNAPSHOT_URL` で任意に追加。
- [YummyAnime / Yani](https://api.yani.tv/swagger) — 任意のメタデータ取得元。提供元の許可とアプリケーショントークンが必要 (`MAPPINGS_ENABLE_YUMMYANI=1`, `MAPPINGS_YUMMYANI_APPLICATION_TOKEN`)。MALSync 拡張中は定期収集・リリースを一時停止し、手動実行のみ可能です。 `MAPPINGS_YUMMYANI_PERMISSION_CONFIRMED=1`.
- [Annict](https://annict.com/en/terms/api) — Annict 作品 API — MAL ID、168 時間間隔。Secret `MAPPINGS_ANNICT_ACCESS_TOKEN` と許可 `MAPPINGS_ANNICT_PERMISSION_CONFIRMED=1` が必要です。
- [animap.id](https://animap.id/docs/map) — 48 時間ごとの一括 ID 取得。確認済みの 2 つのアンカーに基づく不足 ID のみ。
- [athanasso/anime-offline-database](https://github.com/athanasso/anime-offline-database) — 週次 ODbL-1.0 データ。派生した対応関係を独立した証拠として数えません。
- [rensetsu/db.rensetsu.public-dump (SilverYasha)](https://github.com/rensetsu/db.rensetsu.public-dump)

`amdb:<anchor_id>` は安定した作品 ID です。外部 ID は根拠のある別名として扱い、内部 `entity_id` はビルドごとの値です。競合する対応先は自動選択しません。 [Identity contract](../docs/IDENTITY.md).

</details>

<a name="入力データと出典"></a>
<a name="section-05"></a>

<details>
<summary><strong>入力データと出典</strong></summary>

公開バルクデータを読み込み、実行用の対応グラフを作る前に出典情報を記録します。各レコードに元データと独立した証拠グループを結び付け、ミラーを別々の証拠として数えません。

直接ソースは作品間の対応を裏付けます。AnimeAPI、AnimeAggregations、AnimeThemes の参照データ、Wikidata の複数 ID は、二つ以上の矛盾しない既存 anchor に照合した場合だけ補完を行います。作品とシーズンや派生作品の混同を防ぎます。

元 URL、ハッシュ、バージョンはリリースマニフェストに記録されます。入力の設定は `anime_mapping_db/config.py` にあります。配布 SQLite の検索時に外部 REST API は必要ありません。

```text
1. 公開データの取得
2. 独立した出典ごとの証拠グループ化
3. 直接リンクの評価と検証
4. 競合判定と安定した作品 ID
5. 監査、軽量化、リリース作成
```

</details>

<a name="データベース設計"></a>
<a name="section-06"></a>

<details>
<summary><strong>データベース設計</strong></summary>

軽量な `mappings.db` は ID ノード、対応エッジ、方向付き競合、安定した作品、リダイレクトと手動修正を持ちます。無制限のグラフ探索ではなく、直接のインデックス検索向けです。

`mappings-evidence.db` は入力データ、観測レコード、独立性グループ、対応の根拠を保存します。通常の ID 検索アプリには実行用 DB だけで十分です。両方とも検査後に公開します。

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

<a name="クイックスタート"></a>
<a name="section-07"></a>

## クイックスタート

Python 3.11+:

```bash
git clone https://github.com/anime-db-project/anime-mapping-db.git
cd anime-mapping-db
python -m pip install -e .
python -m anime_mapping_db build --force
python -m anime_mapping_db status
```

<a name="リゾルバーの利用"></a>
<a name="section-08"></a>

## リゾルバーの利用

照会はプロバイダー名と外部 ID を受け取り、確認済みで曖昧でない直接の対応先のみを返します。MAL と AniList の同じ数値は、それだけでは同一作品を意味しません。

Python の MappingResolver または SQLite を利用できます。安定 ID は entity/anchor テーブルで管理されます。安全な直接照会を再帰的なグラフ探索に置き換えないでください。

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

<a name="データベースの利用方法"></a>
<a name="section-09"></a>

## データベースの利用方法

公開済みのファイルを利用すれば、ID 検索のためにビルダーや API トークンは必要ありません。用途に合う方法を選べます。

- **Python から利用.** `MappingResolver` を使いボット、収集ツール、作品カタログで ID を照合します。
- **SQLite で直接照会.** Python、Rust、Go、Node.js などの SQLite ドライバーからオフラインで利用します。
- **データ分析・インポート.** TSV / JSONL を分析処理や外部データベースへ取り込みます。
- **共通の作品 ID.** `amdb:<anchor_id>` を保存して別プロジェクトの同じ作品へ接続します。
- **出典を調査.** 証拠データベースで疑わしい対応の根拠を確認します。

ビルドせずに配布 SQLite を取得できます。

```bash
curl -fL -o mappings.db \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db
```

リポジトリの Python パッケージをインストールして `MappingResolver` を利用します（`python -m pip install -e .`）。

```python
from anime_mapping_db.resolver import MappingResolver

resolver = MappingResolver("mappings.db")
if resolver.available:
    matches = resolver.resolve({"mal": "1"})
    print(matches)  # Verified, direct and conflict-safe provider IDs
```

標準の Python `sqlite3` で安定した AMDB ID と外部 ID を読む例です。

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

この SQL は **AMDB 作品グループ**を表示し、厳密な一段階の resolver と同義ではありません。競合を除いた直接照会には `MappingResolver.resolve()` を使います。保存するのは `entity_id` ではなく `anchor_id` です。

TSV / JSONL ファイルは `zstd` で展開して処理できます。フィールドはリリース節を参照してください。

```bash
curl -fL -o mappings.tsv.zst \
  https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.tsv.zst
zstd -dc mappings.tsv.zst | head -n 5
```

Timestamp DB と併用する場合は互換のあるリリースとマニフェストを確認し、SHA-256 を検証してください。

<a name="信頼度と競合"></a>
<a name="section-10"></a>

<details>
<summary><strong>信頼度と競合</strong></summary>

信頼度はソースの最大重み、独立した証拠グループ数、補助記録から計算します。十分強い一つのソースか二つの独立グループがあれば受理できます。弱いリンクは候補として残ります。

競合は方向付きです。`A → B` が曖昧でも逆方向は安全な場合があります。手動上書きは採用・拒否を監査履歴とともに保持します。他アプリへの影響を考慮して変更してください。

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

<a name="データベースとリリース"></a>
<a name="section-11"></a>

## データベースとリリース

アプリから使う場合は最新リリースの `mappings.db.zst` と `manifest.json` を取得してください。`mappings-evidence.db.zst` は出典、`mappings.tsv.zst` と `mappings.jsonl.zst` は移植用の出力です。定期リリースはソース変更時に公開されます。

- [Latest release](https://github.com/anime-db-project/anime-mapping-db/releases/latest)
- [Runtime database (zstd)](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/mappings.db.zst)
- [Release manifest](https://github.com/anime-db-project/anime-mapping-db/releases/latest/download/manifest.json)

```text
data/mappings/mappings.db
data/mappings/mappings-evidence.db
```

<a name="リリースと導入"></a>
<a name="section-12"></a>

## リリースと導入

リリースには実行用・証拠用 SQLite、zstd 圧縮版、移植可能なテキスト出力、マニフェスト、SHA-256 が含まれます。テキスト出力は矛盾を除いた方向付きルートであり、未加工のグラフではありません。

`manifest.json` がスキーマ、生成サイズ、元データのバージョン、ハッシュ、件数、fingerprint の基準です。値はビルドごとに変わるため、README に固定の件数を記載しません。ダウンロード後はハッシュを検証してください。

プロジェクトの変更、定期確認、タグ、手動実行でリリースを作成できます。元データに変更がない定期確認では公開を省略できます。GitHub 標準のソースアーカイブを重複添付しません。

| ファイル | 用途 |
| --- | --- |
| `mappings.db` | 実行用の軽量 SQLite |
| `mappings.db.zst` | アプリ向け圧縮実行 DB |
| `mappings-evidence.db.zst` | 出典・証拠 DB の圧縮版 |
| `mappings.tsv.zst` | 安全な方向付き TSV |
| `mappings.jsonl.zst` | 安全な方向付き JSON Lines |
| `manifest.json` | スキーマ、元データ、件数、ハッシュ |
| `SHA256SUMS` | SHA-256 チェックサム |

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

`source_provider` — 元プロバイダー; `source_id` — 元 ID; `target_provider` — 先プロバイダー; `target_id` — 先 ID; `confidence` — 信頼度; `evidence_count` — 証拠レコード数; `evidence_group_count` — 独立グループ数; `max_weight` — 最大重み; `origin` — ルートの出典

<a name="検証と開発"></a>
<a name="section-13"></a>

<details>
<summary><strong>検証と開発</strong></summary>

CI はテスト、書式、SQLite の整合性、anchor とリダイレクト、信頼度、競合、出力、パッケージを確認します。新しいインポーターには対応するテストも追加してください。

```bash
python -m pip install -e .
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```

[ID の仕様](../docs/IDENTITY.md)

</details>

<a name="ドキュメント"></a>
<a name="section-14"></a>

## ドキュメント

- [Identity and matching](../docs/IDENTITY.md)
- [Data licensing](../DATA_LICENSE.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)
- [anime-db-bot](https://github.com/anime-db-project/anime-db-bot) · [anime-timestamp-db](https://github.com/anime-db-project/anime-timestamp-db)

<a name="ライセンスと出典"></a>
<a name="section-15"></a>

## ライセンスと出典

コードは Apache-2.0 です。生成データには ODbL/DbCL や出典表示義務を含む外部の条件が適用されます。再配布前にライセンス文書を確認してください。 [Apache-2.0](../LICENSE) · [DATA_LICENSE.md](../DATA_LICENSE.md) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

ソースの関連リソースは作品 URL と分けて `source_links` と `source_link_evidence` に格納します。複数の主要・補助サイト、チャンネル、API に対応します。`URLResolver.source_links(source, link_type=None, primary_only=False, language=None)` は種類・アクセス条件・由来を返し、`source_link_evidence(source)` は根拠を返します。公開された招待リンクは手動で確認します。自動情報は観測済みの作品ドメインと設定済みのエンドポイントに由来し、追加リクエストや ID の同一視は行いません。

**フランチャイズと独立データ.** Works（`mappings-works.db` と Registry）はソース固有のフランチャイズ、作品間の関係、エピソード・シーズン・素材の ID、名称、公式リソースを保持します。`franchise:<provider>:<id>` は AMDB 作品を統合しません。`WorkResolver.relations_for_amdb(anchor)`、`franchises_for(provider, id)`、`franchise_members(key)`、`resources(provider, id)`、`names(provider, id)`、`unmatched(provider)` で取得できます。名称とメタデータの一致は候補のみで、自動追加には同じ既存 AMDB グループへの整合した明示的参照が二つ必要です。

`amfr:` レジストリは、確認済み AMDB 作品が二つ以上一致し、明示された名称が共通で、同一ソースの競合やマッピングの矛盾がない場合にのみフランチャイズを統合します。元のキーはエイリアスとして保持します。AniLiberty フランチャイズの収集は任意で、許可を確認した場合に限り `MAPPINGS_ENABLE_ANILIBERTY_FRANCHISES_TITLES=1` と `MAPPINGS_ANILIBERTY_FRANCHISES_TITLES_PERMISSION_CONFIRMED=1` を設定します。

**robots.txt の明示的な許可。** コードで定義されたメタデータ経路について運営者の許可を得た場合のみ、`MAPPINGS_<SOURCE>_ROBOTS_PERMISSION_CONFIRMED=1` を設定してください。経路の手動指定は不要です。既存の収集許可は引き続き必要であり、HTTP のアクセス制限、認証、レート制限、検証不能な robots.txt は回避しません。旧変数 `*_ROBOTS_ALLOWED_PATHS` は使用されません。

AniList は既知の ID を最大 50 件ずつ `id_in` で取得します。AniList と aniSearch は一時的な障害時にも検証済みの結果を `partial` として保持します。完全なカタログではありません。
