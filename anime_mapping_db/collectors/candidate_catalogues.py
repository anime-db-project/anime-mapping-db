"""Authorized metadata catalogues; no episode playback or access bypass."""

from __future__ import annotations

import gzip
import io
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, parse_qs
from xml.etree import ElementTree

from anime_mapping_db.collectors.three_catalogues import PublicReader
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

SLUG = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,240}"
# Fixed observed hosts and catalogue paths. Unknown layouts fail closed.
SITEMAPS = {
    "titles_animezone": (
        "https://animezone.pl",
        r"/sitemap-series-\d+\.xml\.gz",
        r"/(?:pl|en)/series/(" + SLUG + r")/?",
    ),
    "titles_frixysubs": (
        "https://frixysubs.pl",
        r"/FrixySubsAnime-sitemap\.xml\.gz",
        r"/anime/(" + SLUG + r")/?",
    ),
    "titles_animexin": (
        "https://animexin.dev",
        r"/anime-sitemap\d*\.xml",
        r"/(?:anime/)?(" + SLUG + r")/?",
    ),
    "titles_anoboye": (
        "https://anoboye.com",
        r"/anime-sitemap\d*\.xml",
        r"/(" + SLUG + r")/?",
    ),
    "titles_donghuastream": (
        "https://donghuastream.org",
        r"/anime-sitemap\d*\.xml",
        r"/anime/(" + SLUG + r")/?",
    ),
    "titles_luciferdonghua": (
        "https://luciferdonghua.in",
        r"/anime-sitemap\d*\.xml",
        r"/anime/(" + SLUG + r")/?",
    ),
    "titles_monoschinos": (
        "https://monoschinos.st",
        r"/sitemap-(?:\d{4}-\d{2}|misc)\.xml",
        r"/anime/(" + SLUG + r")/?",
    ),
}
HTML = {
    "titles_animeav1": ("https://animeav1.com", r"/media/(" + SLUG + r")/?"),
    "titles_latanime": ("https://latanime.org", r"/anime/(" + SLUG + r")/?"),
    "titles_voiranime": ("https://voiranime.cx", r"/anime/(" + SLUG + r")/?"),
}
NEW_IMPORTERS = frozenset(
    (
        *SITEMAPS,
        *HTML,
        "titles_anizone",
        "titles_tsukuyomi",
        "titles_an1me",
        "titles_franime",
        "titles_proxer",
        "titles_animeyard",
        "titles_animeone",
    )
)
MAX_XML = 16_000_000


def sitemap(body):
    if body[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
            body = stream.read(MAX_XML + 1)
    if (
        len(body) > MAX_XML
        or b"<!DOCTYPE" in body.upper()
        or b"<!ENTITY" in body.upper()
    ):
        raise ValueError("Unsafe or oversized sitemap")
    root = ElementTree.fromstring(body)
    kind = root.tag.rsplit("}", 1)[-1]
    if kind not in {"urlset", "sitemapindex"}:
        raise ValueError("Unexpected sitemap type")
    urls = [
        x.text.strip()
        for x in root.iter()
        if x.tag.rsplit("}", 1)[-1] == "loc" and x.text
    ]
    if not urls:
        raise ValueError("Empty sitemap")
    return kind, urls


def on_origin(url, origin):
    u = urlsplit(url)
    return (
        u.scheme == "https" and u.netloc == urlsplit(origin).netloc and not u.fragment
    )


def cards_from_urls(urls, origin, pattern):
    cards = {}
    for url in urls:
        u = urlsplit(url)
        m = re.fullmatch(pattern, u.path)
        if (
            on_origin(url, origin)
            and not u.query
            and m
            and m[1] not in {"anime", "animes", "page", "search", "catalog"}
        ):
            cards.setdefault(m[1], url)
    return cards


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.h1 = []
        self.capture = False
        self.og_title = None

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag in {"a", "link"} and at.get("href"):
            self.links.append(at)
        if tag == "h1" and not self.h1:
            self.capture = True
        if tag == "meta" and at.get("property") == "og:title":
            self.og_title = at.get("content")

    def handle_endtag(self, tag):
        if tag == "h1":
            self.capture = False

    def handle_data(self, data):
        if self.capture:
            self.h1.append(data)


def page_data(body):
    page = Page()
    page.feed(body)
    return page


def row_for(provider, native, url, names=None, field="sitemap"):
    row = {"id": native, "title_names": names or []}
    add_observed(row, provider, native, url, field)
    return row


def enrich(reader, provider, cards, previous, field):
    # Reuse details only when the exact observed URL is unchanged. Names never
    # inferred from slugs. Unconfirmed references stay outside equivalence graph.
    prior = {r["id"]: r for r in previous or []}
    rows = {i: row_for(provider, i, u, field=field) for i, u in cards.items()}
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("detail_checked_at")
            and old.get("title_urls") == row.get("title_urls")
        ):
            rows[native] = old
    budget = min(50, reader.paced.policy.max_requests - reader.paced.requests)
    from datetime import datetime, timezone

    for native in sorted(rows, key=lambda x: (rows[x].get("detail_checked_at", ""), x))[
        :budget
    ]:
        # A denied card ends enrichment but does not invalidate a complete sitemap.
        try:
            page = page_data(reader.get(cards[native]).text)
        except (ValueError, __import__("httpx").HTTPError):
            break
        title = " ".join("".join(page.h1).split())
        if not title:
            continue
        row = rows[native]
        row["title_names"] = project_names(
            {"title": title}, (("title", "und", "primary"),)
        )
        row["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return list(rows.values())


def fetch_sitemap(client, importer, provider, url, previous):
    origin, subpattern, pattern = SITEMAPS[importer]
    reader = PublicReader(client, importer, origin)
    kind, locations = sitemap(reader.get(url).content)
    if kind == "sitemapindex":
        children = [
            u
            for u in locations
            if on_origin(u, origin)
            and not urlsplit(u).query
            and re.fullmatch(subpattern, urlsplit(u).path)
        ]
        if not children or len(children) > 150:
            raise ValueError("Invalid title sitemap index")
        locations = []
        for child in sorted(set(children)):
            kind, links = sitemap(reader.get(child).content)
            if kind != "urlset":
                raise ValueError("Nested sitemap not supported")
            locations.extend(links)
    cards = cards_from_urls(locations, origin, pattern)
    if not cards:
        raise ValueError("No title-level cards")
    return enrich(reader, provider, cards, previous, "sitemap")


def fetch_html(client, importer, provider, url, previous):
    origin, pattern = HTML[importer]
    reader = PublicReader(client, importer, origin)
    cards = {}
    seen = set()
    current = url
    while current:
        if current in seen or len(seen) >= 150:
            raise ValueError("Repeated or excessive catalogue pagination")
        seen.add(current)
        page = page_data(reader.get(current).text)
        cards.update(
            cards_from_urls(
                (urljoin(current, a["href"]) for a in page.links), origin, pattern
            )
        )
        nxt = {
            urljoin(current, a["href"])
            for a in page.links
            if "next" in (a.get("rel") or "").split()
        }
        if not nxt:
            current_page = parse_qs(urlsplit(current).query).get("page", ["1"])
            if len(current_page) == 1 and current_page[0].isdigit():
                number = int(current_page[0]) + 1
                nxt = {
                    urljoin(current, a["href"])
                    for a in page.links
                    if parse_qs(urlsplit(urljoin(current, a["href"])).query)
                    == {"page": [str(number)]}
                    and on_origin(urljoin(current, a["href"]), origin)
                    and urlsplit(urljoin(current, a["href"])).path.rstrip("/")
                    == urlsplit(url).path.rstrip("/")
                }
        if len(nxt) > 1:
            raise ValueError("Ambiguous catalogue pagination")
        current = next(iter(nxt), None)
        if current and (
            not on_origin(current, origin)
            or urlsplit(current).path.rstrip("/") != urlsplit(url).path.rstrip("/")
        ):
            raise ValueError("Unexpected pagination route")
    if not cards:
        raise ValueError("No title cards in catalogue")
    # HTML discovery is partial unless pagination is explicitly exposed; retain
    # prior cards to avoid losing IDs if the visible list is limited.
    fresh = enrich(reader, provider, cards, previous, "catalogue_page")
    merged = {r["id"]: r for r in previous or []}
    merged.update((r["id"], r) for r in fresh)
    return list(merged.values())


def fetch_an1me(client, url):
    origin = "https://an1me.to"
    reader = PublicReader(client, "titles_an1me", origin)
    rows = {}
    total = pages = None
    for page in range(1, 1001):
        response = reader.get(
            url + f"?per_page=100&page={page}&_fields=id,slug,title,link",
            accept="application/json",
        )
        current_total = int(response.headers["X-WP-Total"])
        current_pages = int(response.headers["X-WP-TotalPages"])
        if total is None:
            total, pages = current_total, current_pages
        if (total, pages) != (current_total, current_pages) or not 1 <= pages <= 1000:
            raise ValueError("Changing or invalid WordPress pagination")
        data = response.json()
        if not isinstance(data, list) or len(data) != min(
            100, total - (page - 1) * 100
        ):
            raise ValueError("Incomplete WordPress page")
        for item in data:
            native = str(item["id"])
            slug = item["slug"]
            if (
                not re.fullmatch(r"[1-9]\d*", native)
                or not re.fullmatch(SLUG, slug)
                or native in rows
            ):
                raise ValueError("Invalid or duplicate An1me identity")
            title = __import__("html").unescape(item["title"]["rendered"])
            row = row_for(
                "an1me",
                native,
                item["link"],
                project_names({"title": title}, (("title", "und", "primary"),)),
                "api.link",
            )
            row["slug"] = slug
            add_observed(
                row, "an1me", native, item["link"], "api.link", checked_page=True
            )
            add_observed(row, "an1me_slug", slug, item["link"], "api.link")
            rows[native] = row
        if page == pages:
            if len(rows) != total:
                raise ValueError("Incomplete An1me snapshot")
            return list(rows.values())
    raise ValueError("An1me page limit")


def fetch_franime(client, url):
    origin = "https://franime.fr"
    reader = PublicReader(client, "titles_franime", origin)
    rows = {}
    for address in reader.get(url, accept="text/plain").text.splitlines():
        u = urlsplit(address.strip())
        m = re.fullmatch(r"/anime/(" + SLUG + r")/?", u.path)
        q = parse_qs(u.query)
        season = q.get("s", [])
        observed = q.get("anime_id", [])
        if (
            not on_origin(address, origin)
            or not m
            or len(season) != 1
            or not re.fullmatch(r"[1-9]\d*", season[0])
        ):
            continue
        # The numeric anime_id may be upstream Kitsu; do not claim independent
        # numeric IDs without evidence. The observed slug+season is scoped.
        native = m[1] + "?s=" + season[0]
        row = rows.setdefault(
            native,
            {
                "id": native,
                "title_names": [],
                "external_references": {"franime_series": [m[1]]},
            },
        )
        if len(observed) == 1 and re.fullmatch(r"[1-9]\d*", observed[0]):
            values = row["external_references"].setdefault("franime_observed_id", [])
            if observed[0] not in values:
                values.append(observed[0])
    if not rows:
        raise ValueError("Empty FRAnime catalogue")
    return list(rows.values())


def fetch_proxer(client, url):
    import os

    token = os.environ.get("MAPPINGS_PROXER_API_KEY", "").strip()
    if not token:
        raise ValueError("Proxer API key required")
    reader = PublicReader(client, "titles_proxer", "https://proxer.me")
    rows = {}
    for page in range(1000):
        payload = reader.get(
            url + f"?type=all-anime&p={page}&limit=100", accept="application/json"
        ).json()
        if payload.get("error") != 0 or not isinstance(payload.get("data"), list):
            raise ValueError("Proxer catalogue API error")
        data = payload["data"]
        if not data:
            if rows:
                return list(rows.values())
            raise ValueError("Empty Proxer catalogue")
        before = len(rows)
        for item in data:
            native = str(item["id"])
            if not re.fullmatch(r"[1-9]\d*", native):
                raise ValueError("Invalid Proxer ID")
            if item.get("kat") != "anime":
                continue
            names = project_names(item, (("name", "und", "primary"),))
            row = rows.setdefault(native, {"id": native, "title_names": []})
            for name in names:
                if name not in row["title_names"]:
                    row["title_names"].append(name)
        if len(rows) == before and len(data) == 100:
            raise ValueError("No new anime IDs; Proxer pagination unverified")
        if len(data) < 100:
            if not rows:
                raise ValueError("Empty Proxer anime catalogue")
            return list(rows.values())
    raise ValueError("Proxer pagination exceeds budget")


def fetch_numbered_site(client, importer, provider, url, previous):
    origin = (
        "https://animeone.click" if provider == "animeone" else "https://animeyard.org"
    )
    reader = PublicReader(client, importer, origin)
    kind, links = sitemap(reader.get(url).content)
    if kind == "sitemapindex":
        children = [
            u
            for u in links
            if on_origin(u, origin)
            and not urlsplit(u).query
            and re.fullmatch(r"/news_pages(?:_?\d+)?\.xml", urlsplit(u).path)
        ]
        if not children:
            raise ValueError("Missing title sitemap")
        links = []
        for child in sorted(set(children)):
            kind, locs = sitemap(reader.get(child).content)
            if kind != "urlset":
                raise ValueError("Unexpected title sitemap")
            links.extend(locs)
    elif kind != "urlset":
        raise ValueError("Unexpected title sitemap")
    cards = cards_from_urls(
        links, origin, r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-[A-Za-z0-9_-]+\.html"
    )
    if not cards:
        raise ValueError("No numbered title cards")
    rows = enrich(reader, provider, cards, previous, "sitemap")
    for row in rows:
        match = re.fullmatch(
            r"/(?:[A-Za-z0-9_-]+/)*([1-9]\d*)-([A-Za-z0-9_-]+)\.html",
            urlsplit(cards[row["id"]]).path,
        )
        if match and match[1] == row["id"]:
            row["slug"] = match[2]
    return rows


def fetch_candidate(client, importer, provider, url, previous=None):
    if importer in {"titles_anizone", "titles_tsukuyomi"}:
        from anime_mapping_db.collectors.dynamic_catalogues import (
            fetch_anizone,
            fetch_tsukuyomi,
        )

        return (fetch_anizone if importer == "titles_anizone" else fetch_tsukuyomi)(
            client, url
        )
    if importer in SITEMAPS:
        return fetch_sitemap(client, importer, provider, url, previous)
    if importer in HTML:
        return fetch_html(client, importer, provider, url, previous)
    if importer == "titles_an1me":
        return fetch_an1me(client, url)
    if importer == "titles_franime":
        return fetch_franime(client, url)
    if importer == "titles_proxer":
        return fetch_proxer(client, url)
    if importer in {"titles_animeyard", "titles_animeone"}:
        return fetch_numbered_site(client, importer, provider, url, previous)
    raise ValueError("Unsupported candidate")
