"""Bounded, permission-gated TioAnime metadata catalogue collection."""

from __future__ import annotations

import json
import logging
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from anime_mapping_db.config.robots_permissions import (
    approved_paths,
    permits_metadata_url,
)
from anime_mapping_db.collectors._public_http import (
    applicable_disallows,
    _normalize_path,
)

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)
from anime_mapping_db.collectors.malsync_authorized import normalize_authorized
from anime_mapping_db.collectors._native_common import slug_id

ORIGIN = "https://tioanime.com"
DIRECTORY = ORIGIN + "/directorio"
_JIKAN = re.compile(r"https?://api\.jikan\.moe/v[0-9]+/anime/([1-9][0-9]*)\b", re.I)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.slugs: set[str] = set()
        self.pages: set[int] = {1}

    def handle_starttag(self, tag, attrs) -> None:
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if not href:
            return
        parts = urlsplit(urljoin(DIRECTORY, href))
        if parts.scheme != "https" or parts.netloc != "tioanime.com":
            return
        match = re.fullmatch(r"/anime/([^/]+)/?", parts.path)
        if match and (slug := slug_id(match[1])):
            self.slugs.add(slug)
        if parts.path.rstrip("/") == "/directorio":
            page = parse_qs(parts.query).get("p", ["1"])[0]
            if page.isascii() and page.isdecimal() and int(page) > 0:
                self.pages.add(int(page))


def fetch_tioanime(client: httpx.Client, url: str) -> list[dict]:
    if url != DIRECTORY:
        raise ValueError("Unverified TioAnime catalogue URL")
    paced = PacedClient(client, load_policy("tioanime"))
    robots_response = paced.get(ORIGIN + "/robots.txt")
    if robots_response.status_code != 200 or "<html" in robots_response.text.lower():
        raise ValueError("TioAnime robots.txt could not be verified")
    # The stdlib parser does not implement wildcard disallow rules consistently.
    # Fail closed rather than risk fetching a disallowed path.
    authorized_rules = (
        applicable_disallows(robots_response.text, user_agent())
        if approved_paths("tioanime")
        else None
    )
    for line in robots_response.text.splitlines():
        rule = line.split("#", 1)[0].strip().lower()
        if (
            authorized_rules is None
            and rule.startswith("disallow:")
            and ("*" in rule or "$" in rule)
        ):
            raise ValueError("Complex robots.txt rule requires operator review")
    robots = RobotFileParser()
    robots.parse(robots_response.text.splitlines())

    def get_html(target: str) -> str:
        if not (
            robots.can_fetch(user_agent(), target)
            if authorized_rules is None
            else not any(
                rule.search(
                    _normalize_path(
                        urlsplit(target).path
                        + (
                            "?" + urlsplit(target).query
                            if urlsplit(target).query
                            else ""
                        )
                    )
                )
                for rule in authorized_rules
            )
        ) and not permits_metadata_url("tioanime", ORIGIN, target):
            raise ValueError("TioAnime robots.txt disallows metadata request")
        response = paced.get(target)
        if response.status_code != 200:
            raise ValueError("Unexpected TioAnime response")
        return response.text

    page = 1
    last = None
    catalogue: set[str] = set()
    overlap_total = 0
    while last is None or page <= last:
        target = DIRECTORY if page == 1 else f"{DIRECTORY}?p={page}"
        links = _Links()
        links.feed(get_html(target))
        if not links.slugs:
            raise ValueError("Empty TioAnime catalogue page")
        if last is None:
            last = max(links.pages)
            if last > 500:
                raise ValueError("Unverified catalogue pagination")
        overlap = len(catalogue.intersection(links.slugs))
        overlap_total += overlap
        if overlap == len(links.slugs) or overlap_total > 10:
            raise ValueError("Repeated or excessive TioAnime pagination overlap")
        if overlap:
            logging.warning(
                "TioAnime catalogue shifted: page=%d, repeated IDs=%d; deduplicating",
                page,
                overlap,
            )
        if page < last and len(links.slugs) != 20:
            raise ValueError("Incomplete intermediate TioAnime catalogue page")
        catalogue.update(links.slugs)
        page += 1

    rows = []
    for slug in sorted(catalogue):
        try:
            html = get_html(f"{ORIGIN}/anime/{slug}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in {404, 410}:
                raise
            # A stale directory link is not evidence that the card still
            # exists. Do not invent a mapping or follow an alternate endpoint.
            logging.warning(
                "TioAnime catalogue contains a missing card; skipping HTTP %d",
                exc.response.status_code,
            )
            continue
        if not re.search(r"<h1(?:\s|>)", html, re.I):
            raise ValueError("Invalid TioAnime metadata page")
        ids = set(_JIKAN.findall(html))
        from anime_mapping_db.collectors.malsync_web import _Metadata
        from anime_mapping_db.title_names import project_names

        metadata = _Metadata()
        metadata.feed(html)
        names = project_names(
            {"h1": [" ".join(v.split()) for v in metadata.headings]},
            (("h1", "und", "primary"),),
        )
        # Multiple explicit references are ambiguous and never guessed.
        rows.append(
            {
                "id": slug,
                "scope": "title",
                "title_urls": [
                    {
                        "provider": "tioanime",
                        "id": slug,
                        "url": f"{ORIGIN}/anime/{slug}",
                        "field": "catalogue_page",
                    }
                ],
                "mal": next(iter(ids)) if len(ids) == 1 else None,
                **({"title_names": names} if names else {}),
            }
        )
    return rows


def download_tioanime(url: str, target: Path, *, timeout: float) -> None:
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={"Accept": "text/html,text/plain", "User-Agent": user_agent()},
    ) as client:
        rows = fetch_tioanime(client, url)
    target.write_text(json.dumps(rows), encoding="utf-8")
    normalize_authorized(target, "tioanime")
