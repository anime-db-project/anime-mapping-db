"""Shared HTML metadata and sitemap machinery."""

from __future__ import annotations

import re
from collections import defaultdict
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from anime_mapping_db.config.robots_permissions import (
    approved_paths,
    permits_metadata_url,
)
from anime_mapping_db.collectors._public_http import (
    applicable_disallows,
    _normalize_path,
)
from xml.etree import ElementTree

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
    user_agent,
)


_MAX_XML_BYTES = 10_000_000


def _same_origin(url: str, origin: str) -> bool:
    parts = urlsplit(url)
    base = urlsplit(origin)
    return (
        parts.scheme == "https"
        and parts.netloc == base.netloc
        and not parts.fragment
        and not parts.username
        and not parts.password
    )


def _external_link(value: str) -> tuple[str, str] | None:
    parts = urlsplit(value)
    if parts.scheme != "https" or parts.username or parts.password:
        return None
    providers = {
        "myanimelist.net": "mal",
        "www.myanimelist.net": "mal",
        "anilist.co": "anilist",
        "www.anilist.co": "anilist",
    }
    match = re.fullmatch(r"/anime/([1-9][0-9]*)(?:/[^/]*)?/?", parts.path)
    if match and parts.hostname in providers:
        return providers[parts.hostname], match[1]
    return None


class _Metadata(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, set[str]] = defaultdict(set)
        self.links: list[dict[str, str]] = []
        self.who: list[dict[str, str]] = []
        self.sync: list[str] = []
        self._capture: str | None = None
        self._parts: list[str] = []
        self.h1 = False
        self._in_h1 = False
        self.headings: list[str] = []

    def handle_starttag(self, tag, attrs) -> None:
        a = {key: value or "" for key, value in attrs}
        if tag == "h1":
            self.h1 = True
            self._in_h1 = True
            self.headings.append("")
        if tag == "meta" and a.get("name") and a.get("content"):
            self.meta[a["name"]].add(a["content"])
        if tag == "a" and a.get("href"):
            self.links.append(a)
        if a.get("id") == "malsync-data":
            self.who.append(a)
        if a.get("id") == "syncData":
            if self._capture is not None:
                raise ValueError("Nested syncData markup")
            self._capture = tag
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._in_h1:
            self.headings[-1] += data
        if self._capture is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1":
            self._in_h1 = False
        if tag == self._capture:
            self.sync.append("".join(self._parts))
            self._capture = None


def _one(values: set[str]) -> str | None:
    if len(values) > 1:
        raise ValueError("Contradictory explicit metadata")
    return next(iter(values), None)


def _link_ids(links: list[dict[str, str]]) -> dict:
    ids: dict[str, set[str]] = defaultdict(set)
    for link in links:
        anchor = _external_link(link["href"])
        if anchor:
            ids[anchor[0]].add(anchor[1])
    return {provider: _one(values) for provider, values in ids.items()}


def fetch_web_catalogue(client, provider, origin, *, pattern, extract, discover=None):
    paced = PacedClient(client, load_policy(provider))
    response = paced.get(origin + "/robots.txt")
    if response.status_code != 200 or "<html" in response.text.lower():
        raise ValueError("Cannot verify robots.txt")
    rules = response.text.splitlines()
    authorized_rules = (
        applicable_disallows(response.text, user_agent())
        if approved_paths(provider)
        else None
    )
    for line in rules:
        directive = line.split("#", 1)[0].strip().lower()
        if (
            authorized_rules is None
            and directive.startswith("disallow:")
            and ("*" in directive or "$" in directive)
        ):
            raise ValueError("Complex robots rules require verification")
    robots = RobotFileParser()
    robots.parse(rules)

    def get(url: str, *, accept: str | None = None) -> httpx.Response:
        if not _same_origin(url, origin) or (
            not (
                robots.can_fetch(user_agent(), url)
                if authorized_rules is None
                else not any(
                    rule.search(
                        _normalize_path(
                            urlsplit(url).path
                            + ("?" + urlsplit(url).query if urlsplit(url).query else "")
                        )
                    )
                    for rule in authorized_rules
                )
            )
            and not permits_metadata_url(provider, origin, url)
        ):
            raise ValueError("Off-origin or disallowed catalogue URL")
        response = paced.get(url, headers={"Accept": accept} if accept else None)
        if response.status_code != 200:
            raise ValueError("Unexpected catalogue response")
        return response

    if discover is not None:
        return discover(origin, get, paced, extract)
    pending = [
        line.split(":", 1)[1].strip()
        for line in rules
        if line.strip().lower().startswith("sitemap:")
    ] or [origin + "/sitemap.xml"]
    seen: set[str] = set()
    titles: set[str] = set()
    while pending:
        sitemap = pending.pop()
        if sitemap in seen:
            continue
        if len(seen) >= 64:
            raise ValueError("Too many sitemap indexes")
        seen.add(sitemap)
        body = get(sitemap).content
        if len(body) > _MAX_XML_BYTES or b"<!DOCTYPE" in body.upper():
            raise ValueError("Invalid or oversized sitemap")
        root = ElementTree.fromstring(body)
        kind = root.tag.rsplit("}", 1)[-1]
        if kind not in {"sitemapindex", "urlset"}:
            raise ValueError("Unrecognized sitemap format")
        for node in root:
            loc = next(
                (child.text for child in node if child.tag.rsplit("}", 1)[-1] == "loc"),
                None,
            )
            if not loc:
                continue
            if kind == "sitemapindex":
                if not _same_origin(loc, origin):
                    raise ValueError("Off-origin sitemap")
                pending.append(loc)
            elif _same_origin(loc, origin):
                parts = urlsplit(loc)
                if not parts.query and re.fullmatch(pattern, parts.path):
                    titles.add(loc)
    if not titles:
        raise ValueError("No title pages discovered in public sitemap")
    if len(titles) > paced.policy.max_requests - paced.requests:
        raise ValueError("Full catalogue exceeds source request budget")
    return [extract(url, get(url).text) for url in sorted(titles)]
