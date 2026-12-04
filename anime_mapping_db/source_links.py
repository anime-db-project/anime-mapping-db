"""Source-level resource links. Separate from title identifiers and graph edges."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from anime_mapping_db.identifier_types import NAMESPACE_TYPES

LINK_TYPES = frozenset(
    {
        "website",
        "mirror",
        "alternative",
        "legacy",
        "api",
        "documentation",
        "telegram_channel",
        "telegram_group",
        "telegram_invite",
        "discord",
        "github",
        "social",
        "support",
        "app",
        "dataset",
        "successor",
    }
)
ACCESS_TYPES = frozenset({"public", "invite", "authorization", "unknown"})
_SOURCE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_HOST = re.compile(
    r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+"
)


def canonical_source(value):
    return NAMESPACE_TYPES.get(value, (value,))[0]


def valid_resource_url(value, *, invite=False):
    """Resource URLs can be roots, but never credentials or arbitrary queries."""
    if not isinstance(value, str) or not 1 <= len(value) <= 1500:
        return False
    if any(ord(c) <= 32 or ord(c) == 127 for c in value) or "\\" in value:
        return False
    try:
        p = urlsplit(value)
        host = p.hostname or ""
        if (
            p.scheme not in {"http", "https"}
            or not _HOST.fullmatch(host)
            or p.netloc != host
            or p.port is not None
            or p.query
            or p.fragment
            or "?" in value
            or "#" in value
            or host.endswith((".local", ".internal", ".invalid", ".test", ".localhost"))
            or host.rsplit(".", 1)[-1].isdigit()
            or re.search(r"%(?:00|0a|0d|2f|5c)", p.path, re.I)
            or any(x in {".", ".."} for x in p.path.split("/"))
        ):
            return False
        telegram_invite = host == "t.me" and bool(
            re.fullmatch(r"/(?:\+|joinchat/)[A-Za-z0-9_-]{8,128}", p.path)
        )
        if invite:
            return p.scheme == "https" and telegram_invite
        return not (
            host == "t.me"
            and (
                p.path.startswith(("/+", "/joinchat/"))
                or re.match(r"/%2b", p.path, re.I)
            )
        )
    except ValueError:
        return False


def create_source_link_tables(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS source_link_urls (
            id INTEGER PRIMARY KEY,
            url TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS source_link_claims (
            source TEXT NOT NULL,
            url_id INTEGER NOT NULL REFERENCES source_link_urls(id),
            link_type TEXT NOT NULL,
            is_primary INTEGER NOT NULL CHECK(is_primary IN (0,1)),
            label TEXT NOT NULL,
            language TEXT NOT NULL,
            access_type TEXT NOT NULL,
            basis TEXT NOT NULL CHECK(basis IN ('manual','automatic')),
            evidence TEXT NOT NULL,
            PRIMARY KEY(source,url_id,link_type,basis,evidence)
        ) WITHOUT ROWID;
        CREATE VIEW IF NOT EXISTS source_links AS
            SELECT c.source,u.url,c.link_type,MAX(c.is_primary) AS is_primary,
              COALESCE(MAX(CASE WHEN c.basis='manual' AND c.label<>'' THEN c.label END),
                       MAX(c.label)) AS label,
              COALESCE(MAX(CASE WHEN c.basis='manual' THEN c.language END),MAX(c.language)) AS language,
              COALESCE(MAX(CASE WHEN c.basis='manual' THEN c.access_type END),MAX(c.access_type)) AS access_type,
              CASE WHEN MIN(c.basis)<>MAX(c.basis) THEN 'hybrid' ELSE MIN(c.basis) END AS basis
            FROM source_link_claims c JOIN source_link_urls u ON u.id=c.url_id
            GROUP BY c.source,u.url,c.link_type;
        CREATE VIEW IF NOT EXISTS source_link_evidence AS
            SELECT c.source,u.url,c.link_type,c.basis,c.evidence
            FROM source_link_claims c JOIN source_link_urls u ON u.id=c.url_id;
    """)


def _claim(source, row, basis):
    kind = row["type"]
    url = row["url"]
    primary = row.get("primary", False)
    label = row.get("label", "")
    language = row.get("language", "und")
    access = row.get("access", "public")
    evidence = row["evidence"]
    if (
        not _SOURCE.fullmatch(source)
        or kind not in LINK_TYPES
        or not valid_resource_url(url, invite=kind == "telegram_invite")
        or type(primary) is not bool
        or not isinstance(label, str)
        or len(label) > 200
        or not isinstance(language, str)
        or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language)
        or access not in ACCESS_TYPES
        or not isinstance(evidence, str)
        or not evidence
        or len(evidence) > 1500
        or (
            kind == "telegram_invite"
            and (
                basis != "manual"
                or access != "invite"
                or not valid_resource_url(evidence)
            )
        )
    ):
        raise ValueError(f"Invalid source link for {source}: {kind}")
    if kind.startswith("telegram_") and urlsplit(url).hostname != "t.me":
        raise ValueError("Invalid Telegram resource host")
    return (
        canonical_source(source),
        url.rstrip("/") if urlsplit(url).path == "/" else url,
        kind,
        int(primary),
        label,
        language,
        access,
        basis,
        evidence,
    )


def _store(conn, rows):
    rows = sorted(set(rows))
    conn.executemany(
        "INSERT OR IGNORE INTO source_link_urls(url) VALUES(?)",
        [(x,) for x in sorted({r[1] for r in rows})],
    )
    conn.executemany(
        """INSERT OR REPLACE INTO source_link_claims
        SELECT ?,id,?,?,?,?,?,?,? FROM source_link_urls WHERE url=?""",
        [(r[0], *r[2:], r[1]) for r in rows],
    )


def load_source_links(conn, config):
    """Manual resource metadata and existing curated origins, validated first."""
    rows = []
    kinds = {
        "official": "website",
        "regional": "alternative",
        "mirror": "mirror",
        "alternative": "alternative",
        "legacy": "legacy",
    }
    for provider, item in config["providers"].items():
        for origin in item.get("origins", []):
            if (
                origin["kind"] not in kinds
                or urlsplit(origin["url"]).hostname == "t.me"
            ):
                continue
            rows.append(
                _claim(
                    provider,
                    {
                        "type": kinds[origin["kind"]],
                        "url": origin["url"],
                        "primary": origin["preferred"],
                        "language": origin.get("language", "und"),
                        "evidence": origin["evidence"],
                    },
                    "manual",
                )
            )
    for source, links in config.get("source_links", {}).items():
        for link in links:
            rows.append(_claim(source, link, "manual"))
    create_source_link_tables(conn)
    conn.execute("DELETE FROM source_link_claims")
    conn.execute("DELETE FROM source_link_urls")
    _store(conn, rows)


def refresh_automatic_source_links(conn):
    """Use observed title origins and configured source endpoints, no extra requests."""
    from anime_mapping_db.config import SOURCE_SPECS
    from anime_mapping_db.config.title_catalogue_specs import CATALOGUES

    rows = []
    roles = {}
    for source, url, kind in conn.execute(
        "SELECT source,url,link_type FROM source_links WHERE basis IN ('manual','hybrid') "
        "AND link_type IN ('website','alternative','mirror','legacy') ORDER BY link_type"
    ):
        roles.setdefault((source, url), kind)
    # An unverified or withdrawn curated origin is not a recommendation,
    # even when an older source snapshot still contains title links on it.
    candidates = {
        (canonical_source(provider), urlsplit(url).hostname)
        for provider, url in conn.execute(
            "SELECT provider,url FROM manual_source_urls WHERE kind='candidate'"
        )
    }
    # Only domains already observed in valid title URL claims. Never treat the
    # generic Telegram platform as a provider homepage.
    for provider, scheme, host in conn.execute(
        "SELECT DISTINCT provider,scheme,host FROM title_url_parts"
    ):
        if host == "t.me" or (canonical_source(provider), host) in candidates:
            continue
        url = f"{scheme}://{host}"
        if valid_resource_url(url):
            rows.append(
                _claim(
                    provider,
                    {
                        "type": roles.get((canonical_source(provider), url), "website"),
                        "url": url,
                        "evidence": "Observed title URL origin",
                    },
                    "automatic",
                )
            )

    def configured_dataset(source, address, evidence):
        if valid_resource_url(address):
            rows.append(
                _claim(
                    source,
                    {
                        "type": "dataset",
                        "url": address,
                        "evidence": evidence,
                    },
                    "automatic",
                )
            )

    # Known fixed catalogue endpoints; no secrets, query strings or redirects.
    for importer, (provider, url, mode) in CATALOGUES.items():
        p = urlsplit(url)
        if importer == "titles_dublyazhnaya":
            provider = "dublyazhnaya"
        if importer == "titles_soruly_chinese":
            provider = "soruly_chinese"
        if p.hostname == "telegram.org":
            continue
        if p.hostname == "raw.githubusercontent.com":
            configured_dataset(provider, url, "Configured catalogue data file")
            parts = p.path.split("/")
            url = f"https://github.com/{parts[1]}/{parts[2]}"
            kind = "github"
        elif p.hostname.startswith(("api.", "graphql.")) or "/api/" in p.path:
            kind = "api"
        elif mode == "single" or p.path.endswith((".xml", ".xml.gz", ".txt", ".json")):
            kind = "dataset"
        else:
            continue
        if valid_resource_url(url):
            rows.append(
                _claim(
                    provider,
                    {
                        "type": kind,
                        "url": url,
                        "evidence": "Configured catalogue endpoint",
                        "access": (
                            "authorization"
                            if importer
                            in {
                                "titles_mal",
                                "titles_proxer",
                                "titles_simkl",
                                "titles_tmdb_movie",
                                "titles_tmdb_tv",
                            }
                            else "unknown"
                        )
                        if kind == "api"
                        else "public",
                    },
                    "automatic",
                )
            )
    for spec in SOURCE_SPECS:
        if spec.importer in CATALOGUES:
            continue
        source = "kodik" if spec.importer.startswith("kodik_") else spec.importer
        if not _SOURCE.fullmatch(source):
            continue
        p = urlsplit(spec.url)
        if p.hostname == "raw.githubusercontent.com" or p.hostname == "github.com":
            configured_dataset(source, spec.url, "Configured data file")
            parts = p.path.split("/")
            if len(parts) < 3:
                continue
            url = f"https://github.com/{parts[1]}/{parts[2]}"
            kind = "dataset"
        elif p.hostname and (
            p.hostname.startswith("api.")
            or "/api/" in p.path
            or p.hostname == "kodik-api.com"
        ):
            url = spec.url
            kind = "api"
        else:
            continue
        if not valid_resource_url(url):
            continue
        rows.append(
            _claim(
                source,
                {
                    "type": kind,
                    "url": url,
                    "evidence": "Configured source endpoint",
                    "access": "authorization"
                    if spec.credential_env
                    else ("unknown" if kind == "api" else "public"),
                },
                "automatic",
            )
        )
    conn.execute("DELETE FROM source_link_claims WHERE basis='automatic'")
    _store(conn, rows)
    conn.execute(
        "DELETE FROM source_link_urls WHERE id NOT IN (SELECT url_id FROM source_link_claims)"
    )
