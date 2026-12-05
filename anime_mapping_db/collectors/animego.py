"""Public title metadata only. Permission and robots checks precede collection."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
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
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import parse_card_id, observed_url

ORIGIN = "https://animego.me"
DIRECTORY = ORIGIN + "/anime"
_CARD = re.compile(r"/anime/([a-z0-9][a-z0-9-]{0,240})-([1-9][0-9]*)/?")
_PAGE = re.compile(r"/anime/([1-9][0-9]*)/?")


def card(url):
    u = urlsplit(urljoin(DIRECTORY, url))
    if u.scheme != "https" or u.netloc != "animego.me" or u.query or u.fragment:
        return None
    m = _CARD.fullmatch(u.path)
    if m:
        return m[2], m[1], ORIGIN + u.path.rstrip("/")
    return None


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cards = {}
        self.pages = set()
        self.titles = []
        self.synonyms = []
        self.same_as = []
        self.capture = []
        self.depth = 0
        self.catalogue_depth = []
        self.entity_depth = []

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        cls = set((at.get("class") or "").split())
        if tag == "a" and (href := at.get("href")):
            if (self.catalogue_depth or "ani-grid__item-body" in cls) and (
                parsed := card(href)
            ):
                native, slug, url = parsed
                if native in self.cards and self.cards[native] != (slug, url):
                    raise ValueError("Conflicting AnimeGo card slugs")
                self.cards[native] = (slug, url)
            u = urlsplit(urljoin(DIRECTORY, href))
            if (
                u.scheme == "https"
                and u.netloc == "animego.me"
                and not u.query
                and not u.fragment
            ):
                if m := _PAGE.fullmatch(u.path):
                    self.pages.add(int(m[1]))
            if self.entity_depth and at.get("itemprop") == "sameAs":
                self.same_as.append(href)
        if (
            self.entity_depth
            and tag in {"meta", "link"}
            and at.get("itemprop") == "sameAs"
        ):
            self.same_as.append(at.get("content") or at.get("href") or "")
        if tag in {
            "br",
            "hr",
            "img",
            "input",
            "meta",
            "link",
            "source",
            "area",
            "wbr",
            "base",
            "col",
            "embed",
            "param",
            "track",
        }:
            if tag == "br" and self.capture:
                self.capture[-1][2].append(" ")
            return
        self.depth += 1
        if "ani-grid__item" in cls or "ani-grid__item-title" in cls:
            self.catalogue_depth.append(self.depth)
        if "entity" in cls:
            self.entity_depth.append(self.depth)
        if self.entity_depth and ("entity__title" in cls or tag == "h1"):
            self.capture.append([self.depth, self.titles, []])
        elif self.entity_depth and "entity__title-synonyms" in cls:
            self.capture.append([self.depth, self.synonyms, []])

    def handle_data(self, data):
        for _, _, buf in self.capture:
            buf.append(data)

    def handle_endtag(self, tag):
        if tag in {
            "br",
            "hr",
            "img",
            "input",
            "meta",
            "link",
            "source",
            "area",
            "wbr",
            "base",
            "col",
            "embed",
            "param",
            "track",
        }:
            return
        while self.capture and self.capture[-1][0] >= self.depth:
            _, out, buf = self.capture.pop()
            if value := " ".join("".join(buf).split()):
                out.append(value)
        while self.catalogue_depth and self.catalogue_depth[-1] >= self.depth:
            self.catalogue_depth.pop()
        while self.entity_depth and self.entity_depth[-1] >= self.depth:
            self.entity_depth.pop()
        self.depth = max(0, self.depth - 1)


def project_card(url, html):
    parsed = card(url)
    if not parsed:
        raise ValueError("Invalid AnimeGo card URL")
    native, slug, canonical = parsed
    page = Page()
    page.feed(html)
    # A missing title means changed markup or an interstitial: abort snapshot.
    titles = list(dict.fromkeys(page.titles))
    if not titles:
        raise ValueError("AnimeGo metadata title missing")
    names = project_names(
        {
            "title": titles[:1],
            "aliases": list(dict.fromkeys(titles[1:] + page.synonyms)),
        },
        (("title", "und", "primary"), ("aliases", "und", "alias")),
    )
    for claim in names:
        if claim["kind"] == "primary" and re.search(r"[А-Яа-яЁё]", claim["name"]):
            claim["language"] = "ru"
    # Only explicitly marked sameAs links are accepted; never infer from
    # unrelated anchors, search results, a slug, or playback markup.
    refs = {}
    urls = [observed_url("animego", native, canonical, "catalogue_page")]
    for link in page.same_as:
        pair = parse_card_id(link)
        if not pair or pair[0] not in {
            "mal",
            "shikimori",
            "anilist",
            "anidb",
            "kitsu",
            "imdb",
            "kinopoisk",
            "worldart",
            "tmdb_movie",
            "tmdb_tv",
        }:
            continue
        provider, external = pair
        refs.setdefault(provider, set()).add(external)
        if claim := observed_url(provider, external, link, "sameAs"):
            urls.append(claim)
    row = {
        "id": native,
        "slug": slug,
        "title_names": names,
        "title_urls": [u for u in urls if u],
        "external_references": {p: sorted(v) for p, v in refs.items()},
    }
    for p, values in refs.items():
        if len(values) == 1:
            row[p] = next(iter(values))
    return row


def fetch_animego(client: httpx.Client, url: str) -> list[dict]:
    if url != DIRECTORY:
        raise ValueError("Unexpected AnimeGo origin")
    paced = PacedClient(client, load_policy("titles_animego"))
    response = paced.get(ORIGIN + "/robots.txt")
    if (
        response.status_code != 200
        or "<html" in response.text.lower()
        or not re.search(r"(?im)^user-agent:", response.text)
    ):
        raise ValueError("Cannot verify AnimeGo robots.txt")
    authorized_rules = (
        applicable_disallows(response.text, user_agent())
        if approved_paths("titles_animego")
        else None
    )
    for line in response.text.splitlines():
        rule = line.split("#", 1)[0].strip().lower()
        if (
            authorized_rules is None
            and rule.startswith(("disallow:", "allow:"))
            and ("*" in rule or "$" in rule)
        ):
            raise ValueError("Complex AnimeGo robots rule requires review")
    robots = RobotFileParser()
    robots.parse(response.text.splitlines())

    def html(target):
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
        ) and not permits_metadata_url("titles_animego", ORIGIN, target):
            raise ValueError("AnimeGo robots.txt disallows metadata request")
        # No redirect following, proxy rotation, challenge solving or hidden API.
        r = paced.get(target)
        if r.status_code != 200 or len(r.content) > 5 * 1024 * 1024:
            raise ValueError("Unexpected AnimeGo response")
        return r.text

    cards = {}
    page = 1
    page_size = None
    while page <= 500:
        target = DIRECTORY if page == 1 else f"{DIRECTORY}/{page}"
        parsed = Page()
        parsed.feed(html(target))
        if not parsed.cards:
            raise ValueError("Empty AnimeGo catalogue page")
        if set(cards) & set(parsed.cards):
            raise ValueError("Repeated AnimeGo catalogue IDs; snapshot incomplete")
        cards.update(parsed.cards)
        if page_size is None:
            page_size = len(parsed.cards)
        if page + 1 not in parsed.pages:
            # No assumed completion on a changed/truncated page.
            if any(p > page for p in parsed.pages) or len(parsed.cards) >= page_size:
                raise ValueError("AnimeGo pagination changed")
            break
        if len(parsed.cards) != page_size:
            raise ValueError("Incomplete intermediate AnimeGo catalogue page")
        page += 1
    else:
        raise ValueError("AnimeGo pagination budget exhausted")
    return [project_card(url, html(url)) for _, url in sorted(cards.values())]


def fetch_titles(client, url, previous=None, target=None):
    return fetch_animego(client, url)


from anime_mapping_db.title_urls import parse_card_id


def write_aliases(conn, rows, dataset):
    provider = "animego"
    for row in rows:
        claims = row.get("title_urls", [])
        for claim in claims:
            if (
                claim.get("provider") == "animego"
                and (parsed := card(claim.get("url", "")))
                and parsed[:2] == (row["id"], row.get("slug"))
            ):
                conn.execute(
                    "INSERT OR IGNORE INTO identifier_aliases VALUES('animego_slug',?,'animego',?,'current',?)",
                    (row["slug"], row["id"], dataset),
                )
