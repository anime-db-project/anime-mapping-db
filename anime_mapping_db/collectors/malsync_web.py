"""Web source registry and shared snapshot orchestration."""

from __future__ import annotations


import json
import httpx
from anime_mapping_db.collectors.crawler_policy import user_agent
from anime_mapping_db.collectors._web_catalogue import _Metadata as _Metadata
from anime_mapping_db.collectors import (
    aniyan,
    anidream,
    aninexus,
    animepahe,
    animeunity,
    animeonsen,
    animewho,
    hinatasoul,
    witanime,
    miruro,
)

WEB_COLLECTORS = {
    "aniyan": aniyan,
    "anidream": anidream,
    "aninexus": aninexus,
    "animepahe": animepahe,
    "animeunity": animeunity,
    "animeonsen": animeonsen,
    "animewho": animewho,
    "hinatasoul": hinatasoul,
    "witanime": witanime,
    "miruro": miruro,
}
WEB_SOURCES = {k: (m.ORIGIN, m.CARD_PATTERN) for k, m in WEB_COLLECTORS.items()}


def extract_title(provider, url, html):
    return WEB_COLLECTORS[provider].extract_title(url, html)


def fetch_web_catalogue(client, provider, origin):
    return WEB_COLLECTORS[provider].fetch_web(client, origin)


def download_web_catalogue(provider, origin, target, *, timeout):
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={
            "Accept": "text/html,application/xml,text/plain",
            "User-Agent": user_agent(),
        },
    ) as client:
        rows = fetch_web_catalogue(client, provider, origin)
    target.write_text(json.dumps(rows), encoding="utf-8")
    WEB_COLLECTORS[provider].normalize_snapshot(target)
