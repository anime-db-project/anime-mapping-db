"""Public title URL claims. No network requests or guessed domains."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import sqlite3
from contextlib import closing
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlsplit

from anime_mapping_db.storage.read_session import ReadSessionMixin
from anime_mapping_db.manual_urls import create_manual_url_tables

TITLE_URL_PROFILE = (
    "hybrid-url-parts-v2:"
    + hashlib.sha256(
        files("anime_mapping_db.config").joinpath("source_urls.json").read_bytes()
    ).hexdigest()
)

# These are validation rules, not URL-generation templates.
# Existing aggregate parser handles the ten AOD providers.
_CARD_PATHS = {
    "animeone.click": (
        "animeone",
        r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-[A-Za-z0-9_-]+\.html",
    ),
    "animezone.pl": (
        "animezone",
        r"/(?:pl|en)/series/([A-Za-z0-9][A-Za-z0-9_-]{0,240})/?",
    ),
    "frixysubs.pl": ("frixysubs", r"/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"),
    "animexin.dev": ("animexin", r"/(?:anime/)?([A-Za-z0-9][A-Za-z0-9_-]{0,240})/?"),
    "anoboye.com": ("anoboye", r"/([A-Za-z0-9][A-Za-z0-9_-]{0,240})/?"),
    "donghuastream.org": (
        "donghuastream",
        r"/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?",
    ),
    "luciferdonghua.in": (
        "luciferdonghua",
        r"/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?",
    ),
    "animeav1.com": ("animeav1", r"/media/([A-Za-z0-9][A-Za-z0-9_-]{0,240})/?"),
    "anizone.to": ("anizone", r"/anime/([A-Za-z0-9]{8})/?"),
    "tsukuyomi.tv": ("tsukuyomi", r"/anime/[A-Za-z0-9_-]{1,240}-([A-Za-z0-9_-]{6})/?"),
    "latanime.org": ("latanime", r"/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"),
    "monoschinos.st": ("monoschinos", r"/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"),
    "voiranime.cx": ("voiranime", r"/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"),
    "proxer.me": ("proxer", r"/info/([1-9]\d*)/?"),
    "bgm.tv": ("bangumi_episode", r"/ep/([1-9][0-9]*)/?"),
    "animeyard.org": (
        "animeyard",
        r"/(?:[A-Za-z0-9_-]+/)+([1-9]\d*)-[A-Za-z0-9_-]+\.html",
    ),
    "an1me.to": ("an1me_slug", r"/(?:wm|anime)/([A-Za-z0-9][A-Za-z0-9_-]{0,240})/?"),
    "onwavedub.org": ("onwave", r"/anime/([1-9][0-9]*)/?"),
    "anixart-app.com": ("anixart", r"/release/([1-9][0-9]*)/?"),
    "animevost.org": ("animevost", r"/tip/[a-z0-9-]+/([1-9][0-9]*)-[a-z0-9-]+\.html"),
    "bs.to": ("bsto_series", r"/serie/([A-Za-z0-9][A-Za-z0-9_-]{0,240})/?"),
    "animego.me": ("animego", r"/anime/[a-z0-9][a-z0-9-]{0,240}-([1-9][0-9]*)/?"),
    "anilist.co": ("anilist", r"/anime/([1-9]\d*)(?:/[^/]+)?/?"),
    "simkl.com": ("simkl", r"/anime/([1-9]\d*)(?:/[^/]+)?/?"),
    **{
        host: ("shikimori", r"/animes/[az]?([1-9]\d*)(?:-[^/]+)?/?")
        for host in ("shikimori.one", "shikimori.me", "shikimori.org", "shikimori.io")
    },
    "imdb.com": ("imdb", r"/title/(tt[0-9]+)/?"),
    "kinopoisk.ru": ("kinopoisk", r"/(?:film|series)/([1-9]\d*)/?"),
    "themoviedb.org": ("tmdb_movie", r"/movie/([1-9]\d*)(?:-[^/]+)?/?"),
}
# Extra Wikidata properties are read only for URL claims, not mapping edges.
_URL_ONLY_PROPERTIES = {
    "P345": ("imdb", False),
    "P4947": ("tmdb_movie", True),
    "P4983": ("tmdb_tv", True),
    "P2603": ("kinopoisk", True),
    "P4835": ("tvdb", True),
    "P12196": ("tvdb_movie", True),
    "P6127": ("letterboxd_slug", False),
}
_FORBIDDEN_PATH = re.compile(
    r"(?:^|/)(?:embed|player|stream|download|episodes?|api|redir|redirect)(?:/|$)", re.I
)
_DNS = re.compile(
    r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+"
)


def split_public_url(value: object) -> tuple[str, str, str] | None:
    """Accept only public HTTP(S) addresses with nonsecret title-level queries."""
    if not isinstance(value, str) or not 1 <= len(value) <= 1500:
        return None
    if any(ord(c) <= 32 or ord(c) == 127 for c in value) or "\\" in value:
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if (
            parts.scheme not in {"https", "http"}
            or parts.username is not None
            or parts.password is not None
            or parts.port is not None
            or parts.fragment
            or "#" in value
            or not _DNS.fullmatch(host)
            or len(host) > 253
            or host.endswith((".localhost", ".local", ".internal", ".invalid", ".test"))
            or not parts.path.startswith("/")
            or parts.path == "/"
            or _FORBIDDEN_PATH.search(parts.path)
            or re.search(r"%(?:00|0a|0d|2f|5c)", parts.path, re.I)
            or any(segment in {".", ".."} for segment in parts.path.split("/"))
        ):
            return None
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return None
        if host.rsplit(".", 1)[-1].isdigit():
            return None
        if parts.query:
            params = parse_qsl(parts.query, strict_parsing=True, max_num_fields=4)
            if not params or len(dict(params)) != len(params):
                return None
            for key, val in params:
                if (key, val) in {("show", "anime"), ("mode", "view")}:
                    continue
                if key not in {
                    "id",
                    "aid",
                    "tid",
                    "sn",
                    "anime_id",
                } or not re.fullmatch(r"[1-9][0-9]*", val):
                    return None
        return (
            parts.scheme,
            host,
            parts.path + ("?" + parts.query if parts.query else ""),
        )
    except ValueError:
        return None


def parse_card_id(url: object) -> tuple[str, str] | None:
    parts = split_public_url(url)
    if parts is None:
        return None
    # The strict AOD parser covers all ten existing URL namespaces.
    from anime_mapping_db.importers.aggregate_urls import parse_id

    if pair := parse_id(url):
        return pair
    scheme, host, path = parts
    host = host.removeprefix("www.")
    if host == "world-art.ru":
        match = re.fullmatch(r"/animation/animation\.php\?id=([1-9]\d*)", path)
        return ("worldart", match[1]) if match else None
    if host == "themoviedb.org":
        match = re.fullmatch(r"/tv/([1-9]\d*)(?:-[^/]+)?/?", path)
        if match:
            return "tmdb_tv", match[1]
    if host == "wikidata.org":
        match = re.fullmatch(r"/(?:wiki|entity)/(Q[1-9]\d*)/?", path)
        return ("wikidata", match[1]) if match else None
    if host == "bs.to":
        season = re.fullmatch(
            r"/serie/([A-Za-z0-9][A-Za-z0-9_-]{0,240})/([1-9][0-9]*)/?", path
        )
        if season:
            return "bsto_season", season[1] + "?s=" + season[2]
    entry = _CARD_PATHS.get(host)
    if entry:
        match = re.fullmatch(entry[1], path)
        if match:
            return entry[0], match[1]
    return None


def observed_url(
    provider: str,
    external_id: object,
    url: object,
    field: str,
    *,
    checked_page: bool = False,
) -> dict | None:
    """Project an explicit URL, requiring an independently matching ID.

    checked_page is reserved for an existing collector that has already verified
    the requested page and its native ID using title-level markup.
    """
    if type(external_id) not in (str, int) or not split_public_url(url):
        return None
    value = str(external_id)
    if not value or len(value) > 500:
        return None
    if not checked_page and parse_card_id(url) != (provider, value):
        return None
    return {"provider": provider, "id": value, "url": url, "field": field}


def add_observed(
    row: dict,
    provider: str,
    external_id: object,
    url: object,
    field: str,
    *,
    checked_page: bool = False,
) -> None:
    claim = observed_url(provider, external_id, url, field, checked_page=checked_page)
    if claim is not None and claim not in row.setdefault("title_urls", []):
        row["title_urls"].append(claim)


def create_url_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS title_url_parts (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            scheme TEXT NOT NULL, host TEXT NOT NULL,
            prefix TEXT NOT NULL, suffix TEXT NOT NULL,
            embedded TEXT NOT NULL CHECK(embedded IN ('0','1')),
            dataset TEXT NOT NULL, source_field TEXT NOT NULL,
            basis TEXT NOT NULL CHECK(basis IN ('observed','formatter')),
            PRIMARY KEY(provider,external_id,scheme,host,prefix,suffix,embedded,dataset,source_field,basis)
        ) WITHOUT ROWID;
        CREATE VIEW IF NOT EXISTS title_urls AS
            SELECT provider,external_id,
                scheme||'://'||host||prefix||CASE WHEN embedded='1' THEN external_id ELSE '' END||suffix AS url,
                dataset,source_field,basis
            FROM title_url_parts;
        CREATE VIEW IF NOT EXISTS source_urls AS
            SELECT DISTINCT provider,scheme||'://'||host AS url,dataset
            FROM title_url_parts;
        CREATE VIEW IF NOT EXISTS url_templates AS
            SELECT provider,scheme,host,prefix,suffix,
                scheme||'://'||host||prefix||'{id}'||suffix AS template,
                COUNT(DISTINCT external_id) AS observed_ids,
                MAX(basis='formatter') AS supplied_formatter
            FROM title_url_parts WHERE embedded='1'
            GROUP BY provider,scheme,host,prefix,suffix
            HAVING COUNT(DISTINCT external_id)>=3 OR MAX(basis='formatter')=1;
    """)
    create_manual_url_tables(conn)


def _parts(provider, external_id, url, dataset, field, basis="observed"):
    if not isinstance(provider, str) or not re.fullmatch(
        r"[a-z][a-z0-9_]{0,63}", provider
    ):
        return None
    if type(external_id) not in (int, str):
        return None
    value = str(external_id)
    if (
        not value
        or len(value) > 500
        or not isinstance(field, str)
        or not 1 <= len(field) <= 100
    ):
        return None
    address = split_public_url(url)
    if address is None:
        return None
    scheme, host, path = address
    # Replace exactly one bounded occurrence of the existing ID. If this
    # cannot be done losslessly (slug-only URLs, different IDs), keep a literal.
    matches = list(
        re.finditer(r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", path)
    )
    if len(matches) == 1 and re.fullmatch(r"[A-Za-z0-9_-]+", value):
        match = matches[0]
        prefix, suffix, embedded = path[: match.start()], path[match.end() :], "1"
    else:
        prefix, suffix, embedded = path, "", "0"
    return (
        provider,
        value,
        scheme,
        host,
        prefix,
        suffix,
        embedded,
        dataset,
        field,
        basis,
    )


def _binding(binding, field):
    value = binding.get(field, {})
    return value.get("value", "") if isinstance(value, dict) else ""


def _claims(importer: str, path: Path):
    import ijson

    # Raw aggregate sources already supply the exact card URLs.
    if importer == "manami":
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                row = json.loads(line)
                for url in row.get("sources", []):
                    if pair := parse_card_id(url):
                        yield *pair, url, "sources", "observed"
        return
    if importer in {"athanasso", "animap_id"}:
        with path.open("rb") as handle:
            for row in ijson.items(handle, "data.item"):
                for url in row.get("sources", []):
                    if pair := parse_card_id(url):
                        yield *pair, url, "sources", "observed"
                for claim in row.get("title_urls", []):
                    if not isinstance(claim, dict):
                        continue
                    if parse_card_id(claim.get("url")) == (
                        claim.get("provider"),
                        claim.get("id"),
                    ):
                        yield (
                            claim["provider"],
                            claim["id"],
                            claim["url"],
                            claim.get("field"),
                            "observed",
                        )
        return
    if importer in {"wikidata_multi", "wikidata_bahamut"}:
        from anime_mapping_db.importers.wikidata import (
            _WIKIDATA_PROPERTY_FIELDS,
            _wikidata_property_code,
        )

        with path.open("rb") as handle:
            for binding in ijson.items(handle, "results.bindings.item"):
                uri = _binding(binding, "item")
                if pair := parse_card_id(uri):
                    if pair[0] == "wikidata":
                        yield *pair, uri, "item", "observed"
                if importer != "wikidata_multi":
                    continue
                code = _wikidata_property_code(binding)
                field = _WIKIDATA_PROPERTY_FIELDS.get(
                    code or ""
                ) or _URL_ONLY_PROPERTIES.get(code or "")
                formatter, value = (
                    _binding(binding, "formatter"),
                    _binding(binding, "id"),
                )
                if (
                    not field
                    or not isinstance(formatter, str)
                    or formatter.count("$1") != 1
                    or not isinstance(value, str)
                ):
                    continue
                provider, numeric = field
                if (
                    not value
                    or len(value) > 500
                    or (numeric and not re.fullmatch(r"[1-9]\d*", value))
                ):
                    continue
                if provider == "imdb" and not re.fullmatch(r"tt[0-9]+", value):
                    continue
                if provider == "letterboxd_slug" and not re.fullmatch(
                    r"[a-z0-9][a-z0-9-]*", value
                ):
                    continue
                # P1630 must place the ID in the path/query, never in the host.
                try:
                    if "$1" in urlsplit(formatter).netloc:
                        continue
                except ValueError:
                    continue
                yield (
                    provider,
                    value,
                    formatter.replace("$1", quote(value, safe="")),
                    f"P1630:{code}",
                    "formatter",
                )
        return
    from anime_mapping_db.title_names import NATIVE_SOURCES
    from anime_mapping_db.catalogue_quality import admitted_rows

    if importer not in NATIVE_SOURCES:
        return
    with path.open("rb") as handle:
        for row in admitted_rows(importer, ijson.items(handle, "item")):
            if not isinstance(row, dict):
                continue
            for claim in row.get("title_urls", []):
                if not isinstance(claim, dict):
                    continue
                provider, value, url, field = (
                    claim.get(k) for k in ("provider", "id", "url", "field")
                )
                # Native card links are accepted only from validated page collectors,
                # or with a matching ID extracted independently from a known URL.
                checked = (
                    importer
                    in {
                        "aniyan",
                        "anidream",
                        "aninexus",
                        "animeunity",
                        "animeonsen",
                        "animewho",
                        "hinatasoul",
                        "witanime",
                        "miruro",
                        "tioanime",
                    }
                    and provider == NATIVE_SOURCES[importer]
                    and str(row.get("id")) == value
                    and field == "catalogue_page"
                )
                if checked:
                    from anime_mapping_db.collectors.malsync_web import WEB_SOURCES

                    address = split_public_url(url)
                    if importer == "tioanime":
                        from anime_mapping_db.collectors.tioanime import ORIGIN

                        origin, pattern = ORIGIN, r"/anime/([^/]+)/?"
                    else:
                        origin, pattern = WEB_SOURCES[importer]
                    if (
                        not address
                        or address[:2]
                        != (urlsplit(origin).scheme, urlsplit(origin).hostname)
                        or not re.fullmatch(pattern, address[2])
                    ):
                        continue
                from anime_mapping_db.collectors.registry import TITLE_COLLECTORS

                collector = TITLE_COLLECTORS.get(importer)
                if check := getattr(collector, "checked_title_url", None):
                    checked = checked or check(row, provider, value, url, field)
                if observed_url(provider, value, url, field, checked_page=checked):
                    basis_fn = getattr(collector, "title_url_basis", None)
                    basis = (
                        basis_fn(row, provider, value, url, field)
                        if basis_fn
                        else "observed"
                    )
                    yield provider, value, url, field, basis


def write_title_urls(
    conn: sqlite3.Connection,
    importer: str,
    dataset: str,
    path: Path | None,
    previous_db: Path | None = None,
) -> None:
    if path is None:
        if previous_db is None or not previous_db.is_file():
            return
        with closing(
            sqlite3.connect(previous_db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as prior:
            if prior.execute(
                "SELECT 1 FROM sqlite_master WHERE name='title_url_parts'"
            ).fetchone():
                from anime_mapping_db.catalogue_quality import previous_scope_filter

                quality, params = previous_scope_filter(importer, prior)
                conn.executemany(
                    "INSERT OR IGNORE INTO title_url_parts VALUES (?,?,?,?,?,?,?,?,?,?)",
                    prior.execute(
                        "SELECT * FROM title_url_parts WHERE dataset=?" + quality,
                        (dataset, dataset, *params) if params else (dataset,),
                    ),
                )
        return

    def rows():
        for provider, external, url, field, basis in _claims(importer, path):
            if parts := _parts(provider, external, url, dataset, field, basis):
                yield parts

    conn.executemany(
        "INSERT OR IGNORE INTO title_url_parts VALUES (?,?,?,?,?,?,?,?,?,?)", rows()
    )


class URLResolver(ReadSessionMixin):
    """Read observed and formatter-derived title links; never fetch URLs."""

    def __init__(self, path: Path | str):
        super().__init__()
        self.path = Path(path)

    def _connect(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def _query(self, sql, args=()):
        if not self.path.is_file():
            return []
        with self._read_connection() as conn:
            conn.row_factory = sqlite3.Row
            try:
                return [dict(row) for row in conn.execute(sql, args)]
            except sqlite3.OperationalError as exc:
                if str(exc).startswith("no such table: "):
                    return []
                raise

    def urls(self, provider: str, external_id: str) -> list[dict]:
        return self._query(
            "SELECT url,dataset,source_field,basis FROM title_urls WHERE provider=? AND external_id=? "
            "ORDER BY (basis='observed') DESC,(url LIKE 'https://%') DESC,length(url),url,dataset,source_field",
            (provider, str(external_id)),
        )

    def _localized_rows(self, provider: str, rows: list[dict], language: str | None):
        if language is None:
            return rows
        origins = {
            (urlsplit(row["url"]).scheme, urlsplit(row["url"]).netloc)
            for row in self.source_links(provider, language=language)
            if row["link_type"] in {"website", "alternative", "mirror", "legacy"}
            and urlsplit(row["url"]).path in ("", "/")
        }
        return [
            row
            for row in rows
            if (urlsplit(row["url"]).scheme, urlsplit(row["url"]).netloc) in origins
        ]

    def generated_urls(
        self, provider: str, external_id: str, *, language: str | None = None
    ) -> list[dict]:
        """Construct only from curated templates for known IDs; not observations."""
        if not self.path.is_file():
            return []
        with self.session():
            value = str(external_id)
            if not value or len(value) > 500 or not self.path.is_file():
                return []
            rows = self._query(
                "SELECT template,id_pattern,evidence FROM manual_url_templates "
                "WHERE provider=? ORDER BY preferred DESC,(template LIKE 'https://%') DESC,template",
                (provider,),
            )
            if not rows:
                return []
            with self._read_connection() as conn:
                # Both runtime and evidence DBs support indexed native-node and
                # catalogue lookups; do not materialize the complete registry view.
                known = False
                for table in ("nodes", "title_catalogue_ids"):
                    try:
                        if conn.execute(
                            f"SELECT 1 FROM {table} WHERE provider=? AND external_id=? LIMIT 1",
                            (provider, value),
                        ).fetchone():
                            known = True
                            break
                    except sqlite3.OperationalError as exc:
                        if not str(exc).startswith("no such table: "):
                            raise
                if not known:
                    return []
                try:
                    ambiguous = conn.execute(
                        "SELECT 1 FROM identifier_aliases WHERE namespace=? AND external_id=? "
                        "GROUP BY namespace,external_id HAVING COUNT(DISTINCT canonical_id)>1",
                        (provider, value),
                    ).fetchone()
                    if ambiguous:
                        return []
                except sqlite3.OperationalError as exc:
                    if not str(exc).startswith("no such table: "):
                        raise
            result = []
            for row in rows:
                if not re.fullmatch(row["id_pattern"], value):
                    continue
                # Source-specific composite IDs require a lossless formatter.
                # All other identifiers keep the existing single-segment escaping.
                if provider == "onwave_telegram_topic":
                    from anime_mapping_db.collectors.onwave_telegram import (
                        format_title_url,
                    )
                elif provider == "dublyazhnaya_telegram_message":
                    from anime_mapping_db.collectors.dublyazhnaya_telegram import (
                        format_title_url,
                    )
                else:
                    format_title_url = None
                if format_title_url is not None:
                    url = format_title_url(provider, row["template"], value)
                else:
                    url = row["template"].replace("{id}", quote(value, safe=""))
                if url and split_public_url(url):
                    result.append(
                        {
                            "url": url,
                            "dataset": "manual-config",
                            "source_field": row["evidence"],
                            "basis": "generated",
                        }
                    )
            return self._localized_rows(provider, result, language)

    def url_for(
        self,
        provider: str,
        external_id: str,
        *,
        allow_generated: bool = True,
        language: str | None = None,
    ) -> str | None:
        if not self.path.is_file():
            return None
        with self.session():
            rows = self._localized_rows(
                provider, self.urls(provider, external_id), language
            )
            if not rows and allow_generated:
                rows = self.generated_urls(provider, external_id, language=language)
            return rows[0]["url"] if rows else None

    def template_catalogue(self, provider: str) -> list[dict]:
        """Combined catalogue with manual/automatic/hybrid origin, not link verification."""
        return self._query(
            "SELECT template,basis,observed_ids,supplied_formatter,generation_allowed "
            "FROM url_template_catalogue WHERE provider=? ORDER BY generation_allowed DESC,template",
            (provider,),
        )

    def source_url_catalogue(self, provider: str) -> list[dict]:
        return self._query(
            "SELECT url,basis FROM source_url_catalogue WHERE provider=? ORDER BY url",
            (provider,),
        )

    def templates(self, provider: str) -> list[dict]:
        """Patterns actually observed or explicitly supplied by a source."""
        return self._query(
            "SELECT template,observed_ids,supplied_formatter FROM url_templates "
            "WHERE provider=? ORDER BY supplied_formatter DESC,observed_ids DESC,template",
            (provider,),
        )

    def source_links(
        self,
        source: str,
        *,
        link_type: str | None = None,
        primary_only: bool = False,
        language: str | None = None,
    ) -> list[dict]:
        from anime_mapping_db.source_links import canonical_source, LINK_TYPES

        if link_type is not None and link_type not in LINK_TYPES:
            raise ValueError("Unknown source link type")
        sql = "SELECT * FROM source_links WHERE source=?"
        args = [canonical_source(source)]
        if link_type is not None:
            sql += " AND link_type=?"
            args.append(link_type)
        if language is not None:
            if not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language):
                raise ValueError("Invalid source link language")
            sql += " AND language=?"
            args.append(language)
        if primary_only:
            sql += " AND is_primary=1"
        return self._query(sql + " ORDER BY is_primary DESC,link_type,url", args)

    def source_link_evidence(self, source: str) -> list[dict]:
        from anime_mapping_db.source_links import canonical_source

        return self._query(
            "SELECT * FROM source_link_evidence WHERE source=? ORDER BY link_type,url,basis,evidence",
            (canonical_source(source),),
        )

    def source_urls(self, provider: str) -> list[str]:
        if not self.path.is_file():
            return []
        with self.session():
            manual = self._query(
                "SELECT url FROM manual_source_urls WHERE provider=? AND kind<>'candidate' "
                "ORDER BY preferred DESC,(url LIKE 'https://%') DESC,url",
                (provider,),
            )
            # Compact releases already have an indexed origin dictionary. Avoid
            # reconstructing every title URL just to return a provider homepage.
            packed = self._query(
                "SELECT DISTINCT scheme||'://'||host AS url FROM metadata_url_origin_dictionary "
                "WHERE provider=? ORDER BY (url LIKE 'https://%') DESC,url",
                (provider,),
            )
            if not packed and not self._query(
                "SELECT 1 FROM sqlite_master WHERE name='metadata_url_origin_dictionary'"
            ):
                packed = self._query(
                    "SELECT DISTINCT url FROM source_urls WHERE provider=? ORDER BY (url LIKE 'https://%') DESC,url",
                    (provider,),
                )
            return list(dict.fromkeys(row["url"] for row in manual + packed))

    def source_url(self, provider: str) -> str | None:
        urls = self.source_urls(provider)
        return urls[0] if urls else None

    def urls_for_amdb(
        self, anchor: int | str, *, include_generated: bool = False
    ) -> dict:
        if not self.path.is_file():
            return {}
        with self.session():
            from anime_mapping_db.anchors import AnchorResolver

            result = {}
            for provider, ids in AnchorResolver(self.path).ids_for(anchor).items():
                for external in ids:
                    urls = self.urls(provider, external)
                    if not urls and include_generated:
                        urls = self.generated_urls(provider, external)
                    if urls:
                        result.setdefault(provider, {})[external] = urls
            return result

    def ids_from_url(self, url: str) -> list[dict]:
        parts = split_public_url(url)
        if parts is None or not self.path.is_file():
            return []
        scheme, host, path = parts
        # Enumerate exactly the bounded ID occurrences that _parts could have
        # encoded. A bounded candidate list keeps hostile inputs inexpensive;
        # the fallback scans only the known origin and preserves all matches.
        candidates = []
        for match in re.finditer(r"[A-Za-z0-9_-]+", path):
            start, end = match.span()
            starts = [i for i in range(start, end) if i == start or path[i - 1] in "_-"]
            ends = [i for i in range(start + 1, end + 1) if i == end or path[i] in "_-"]
            for left in starts:
                for right in ends:
                    if left < right <= left + 500:
                        candidates.append((path[:left], path[right:], path[left:right]))
                        if len(candidates) > 250:
                            return self._reverse_scan(scheme, host, path)
        with self._read_connection() as conn:
            conn.row_factory = sqlite3.Row
            try:
                # The origin dictionary includes the namespace, so both the ID
                # lookup and membership lookup use indexed composite keys.
                rows = self._literal_matches(conn, scheme, host, path)
                if candidates:
                    values = ",".join("(?,?,?)" for _ in candidates)
                    params = [part for candidate in candidates for part in candidate]
                    rows += conn.execute(
                        f"WITH candidates(prefix,suffix,external_id) AS (VALUES {values}) "
                        "SELECT DISTINCT i.provider,i.external_id FROM candidates c "
                        "JOIN metadata_url_origin_dictionary o ON o.scheme=? AND o.host=? "
                        "JOIN metadata_identity_dictionary i ON i.provider=o.provider AND i.external_id=c.external_id "
                        "JOIN metadata_url_path_dictionary p ON p.prefix=c.prefix AND p.suffix=c.suffix AND p.embedded='1' "
                        "JOIN title_url_parts_packed u ON u.identity_id=i.id AND u.url_origin_id=o.id AND u.url_path_id=p.id",
                        (*params, scheme, host),
                    ).fetchall()
                return [
                    {"provider": provider, "external_id": external}
                    for provider, external in sorted({tuple(row) for row in rows})
                ]
            except sqlite3.OperationalError as exc:
                if not str(exc).startswith("no such table: "):
                    raise
        return self._reverse_scan(scheme, host, path)

    @staticmethod
    def _literal_matches(conn, scheme, host, path):
        # The sparse lookup is optional for older compact releases. Only
        # absence of the table permits using the legacy full reverse index.
        for table in ("title_url_literal_lookup", "title_url_parts_packed"):
            try:
                return conn.execute(
                    "SELECT DISTINCT i.provider,i.external_id "
                    "FROM metadata_url_origin_dictionary o "
                    "JOIN metadata_url_path_dictionary p ON p.prefix=? AND p.suffix='' AND p.embedded='0' "
                    f"JOIN {table} u ON u.url_origin_id=o.id AND u.url_path_id=p.id "
                    "JOIN metadata_identity_dictionary i ON i.id=u.identity_id "
                    "WHERE o.scheme=? AND o.host=?",
                    (path, scheme, host),
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if (
                    table != "title_url_literal_lookup"
                    or str(exc) != "no such table: title_url_literal_lookup"
                ):
                    raise
        return []

    def _reverse_scan(self, scheme: str, host: str, path: str) -> list[dict]:
        # A long dash-heavy path can have thousands of candidate substrings.
        # Instead of expanding every observed URL, match the small dictionary
        # of path templates, extract their native IDs, and look up the packed
        # primary key. CROSS JOIN keeps the large membership table last.
        with self._read_connection() as conn:
            try:
                rows = self._literal_matches(conn, scheme, host, path)
                rows += conn.execute(
                    """
                    SELECT DISTINCT i.provider,i.external_id
                    FROM metadata_url_origin_dictionary o
                    CROSS JOIN metadata_url_path_dictionary p
                    CROSS JOIN metadata_identity_dictionary i
                    CROSS JOIN title_url_parts_packed u
                    WHERE o.scheme=? AND o.host=? AND p.embedded='1'
                      AND length(?)>length(p.prefix)+length(p.suffix)
                      AND substr(?,1,length(p.prefix))=p.prefix
                      AND substr(?,length(?)-length(p.suffix)+1)=p.suffix
                      AND i.provider=o.provider
                      AND i.external_id=substr(?,length(p.prefix)+1,length(?)-length(p.prefix)-length(p.suffix))
                      AND u.identity_id=i.id AND u.url_origin_id=o.id AND u.url_path_id=p.id
                    """,
                    (scheme, host, path, path, path, path, path, path),
                ).fetchall()
                return [
                    {"provider": p, "external_id": v}
                    for p, v in sorted({tuple(row) for row in rows})
                ]
            except sqlite3.OperationalError as exc:
                if not str(exc).startswith("no such table: "):
                    raise
        return self._query(
            "SELECT DISTINCT provider,external_id FROM title_url_parts "
            "WHERE scheme=? AND host=? AND "
            "prefix||CASE WHEN embedded='1' THEN external_id ELSE '' END||suffix=? "
            "ORDER BY provider,external_id",
            (scheme, host, path),
        )
