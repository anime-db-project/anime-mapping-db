"""Small curated public-origin and URL-template registry.

Manual claims never create identity graph edges or per-title observations.
"""

from __future__ import annotations

import json
import re
import sqlite3
from importlib.resources import files
from urllib.parse import urlsplit


from anime_mapping_db.source_links import create_source_link_tables, load_source_links

MANUAL_URL_CONFIG = "source_urls.json"


def create_manual_url_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS manual_url_domains (
            id INTEGER PRIMARY KEY,
            host TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS manual_provider_origins (
            provider TEXT NOT NULL,
            domain_id INTEGER NOT NULL REFERENCES manual_url_domains(id),
            scheme TEXT NOT NULL CHECK(scheme IN ('http','https')),
            kind TEXT NOT NULL CHECK(kind IN ('official','alternative','legacy','mirror','regional','candidate')),
            preferred INTEGER NOT NULL CHECK(preferred IN (0,1)),
            evidence TEXT NOT NULL,
            PRIMARY KEY(provider,domain_id,scheme)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS manual_title_templates (
            provider TEXT NOT NULL,
            domain_id INTEGER NOT NULL,
            scheme TEXT NOT NULL,
            path TEXT NOT NULL,
            id_pattern TEXT NOT NULL,
            evidence TEXT NOT NULL,
            PRIMARY KEY(provider,domain_id,scheme,path),
            FOREIGN KEY(provider,domain_id,scheme)
                REFERENCES manual_provider_origins(provider,domain_id,scheme)
        ) WITHOUT ROWID;
        CREATE VIEW IF NOT EXISTS manual_source_urls AS
            SELECT o.provider,o.scheme||'://'||d.host AS url,o.kind,o.preferred,o.evidence
            FROM manual_provider_origins o JOIN manual_url_domains d ON d.id=o.domain_id;
        CREATE VIEW IF NOT EXISTS manual_url_templates AS
            SELECT t.provider,t.scheme||'://'||d.host||t.path AS template,
                t.id_pattern,t.evidence,o.preferred
            FROM manual_title_templates t
            JOIN manual_url_domains d ON d.id=t.domain_id
            JOIN manual_provider_origins o USING(provider,domain_id,scheme)
            WHERE o.kind<>'candidate';
        DROP VIEW IF EXISTS source_urls;
        CREATE VIEW source_urls AS
            SELECT DISTINCT provider,scheme||'://'||host AS url,dataset
            FROM title_url_parts
            UNION
            SELECT provider,url,'manual-config' FROM manual_source_urls WHERE kind<>'candidate';
        CREATE VIEW IF NOT EXISTS source_url_catalogue AS
            WITH claims AS (
                SELECT DISTINCT provider,scheme||'://'||host AS url,0 AS manual,1 AS automatic
                FROM title_url_parts
                UNION ALL
                SELECT provider,url,1,0 FROM manual_source_urls WHERE kind<>'candidate'
            )
            SELECT provider,url,
                CASE WHEN MAX(manual)=1 AND MAX(automatic)=1 THEN 'hybrid'
                    WHEN MAX(manual)=1 THEN 'manual' ELSE 'automatic' END AS basis
            FROM claims GROUP BY provider,url;
        CREATE VIEW IF NOT EXISTS url_template_catalogue AS
            WITH claims AS (
                SELECT provider,template,0 AS manual,1 AS automatic,observed_ids,supplied_formatter
                FROM url_templates
                UNION ALL
                SELECT provider,template,1,0,0,0 FROM manual_url_templates
            )
            SELECT provider,template,
                CASE WHEN MAX(manual)=1 AND MAX(automatic)=1 THEN 'hybrid'
                    WHEN MAX(manual)=1 THEN 'manual' ELSE 'automatic' END AS basis,
                MAX(observed_ids) AS observed_ids,
                MAX(supplied_formatter) AS supplied_formatter,
                MAX(manual) AS generation_allowed
            FROM claims GROUP BY provider,template;
    """)

    create_source_link_tables(conn)


def load_manual_urls(conn: sqlite3.Connection, config: dict | None = None) -> None:
    """Replace the curated snapshot, validating it before storing any claims."""
    from anime_mapping_db.title_urls import split_public_url

    if config is None:
        config = json.loads(
            files("anime_mapping_db.config")
            .joinpath(MANUAL_URL_CONFIG)
            .read_text(encoding="utf-8")
        )
    if config.get("version") != 1 or not isinstance(config.get("providers"), dict):
        raise ValueError("Invalid manual URL config")
    origins = []
    templates = []
    for provider, item in config["providers"].items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", provider):
            raise ValueError(f"Invalid provider: {provider}")
        accepted = {}
        for origin in item.get("origins", []):
            value = origin["url"]
            parts = split_public_url(value + "/__origin_check__")
            if not parts or value != parts[0] + "://" + parts[1]:
                raise ValueError(f"Invalid public origin: {value}")
            if value in accepted:
                raise ValueError(f"Duplicate origin: {provider} {value}")
            kind = origin["kind"]
            preferred = origin["preferred"]
            evidence = origin["evidence"]
            if (
                kind
                not in {
                    "official",
                    "alternative",
                    "legacy",
                    "mirror",
                    "regional",
                    "candidate",
                }
                or type(preferred) is not bool
                or not evidence
            ):
                raise ValueError(f"Invalid origin metadata: {provider} {value}")
            if kind == "candidate" and preferred:
                raise ValueError("Unverified origin cannot be preferred")
            accepted[value] = kind
            origins.append(
                (provider, parts[1], parts[0], kind, int(preferred), evidence)
            )
        if sum(o["preferred"] for o in item.get("origins", [])) > 1:
            raise ValueError(f"Multiple preferred origins: {provider}")
        for template in item.get("templates", []):
            origin = template["origin"]
            path = template["path"]
            pattern = template["id_pattern"]
            evidence = template["evidence"]
            if origin not in accepted or accepted[origin] == "candidate":
                raise ValueError(f"Unverified template origin: {provider} {origin}")
            if path.count("{id}") != 1 or not path.startswith("/") or not evidence:
                raise ValueError(f"Invalid template: {provider} {path}")
            if not split_public_url(origin + path.replace("{id}", "123")):
                raise ValueError(f"Unsafe template: {provider} {path}")
            if "{" in path.replace("{id}", "") or "}" in path.replace("{id}", ""):
                raise ValueError(f"Unexpected placeholder: {provider} {path}")
            re.compile(pattern)
            parts = urlsplit(origin)
            templates.append(
                (provider, parts.hostname, parts.scheme, path, pattern, evidence)
            )
    conn.execute("DELETE FROM manual_title_templates")
    conn.execute("DELETE FROM manual_provider_origins")
    conn.execute("DELETE FROM manual_url_domains")
    conn.executemany(
        "INSERT INTO manual_url_domains(host) VALUES(?)",
        [(host,) for host in sorted({o[1] for o in origins})],
    )
    conn.executemany(
        "INSERT INTO manual_provider_origins SELECT ?,id,?,?,?,? FROM manual_url_domains WHERE host=?",
        [(p, s, k, pr, e, h) for p, h, s, k, pr, e in origins],
    )
    conn.executemany(
        "INSERT INTO manual_title_templates SELECT ?,id,?,?,?,? FROM manual_url_domains WHERE host=?",
        [(p, s, path, pat, e, h) for p, h, s, path, pat, e in templates],
    )

    load_source_links(conn, config)
