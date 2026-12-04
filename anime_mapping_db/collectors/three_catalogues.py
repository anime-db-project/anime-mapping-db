"""Public catalogue metadata only; no playback, alternate hosts or access bypass."""

from __future__ import annotations

import re
import logging
import os

import httpx
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from anime_mapping_db.collectors.crawler_policy import (
    PacedClient,
    load_policy,
)
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import add_observed

ONWAVE = "https://onwavedub.org"
VOST = "https://animevost.org"
BSTO = "https://bs.to"
VOST_PATH = re.compile(r"/tip/[a-z0-9-]+/([1-9][0-9]*)-([a-z0-9-]+)\.html")
BS_PATH = re.compile(r"/serie/([A-Za-z0-9][A-Za-z0-9_-]{0,240})(?:/([1-9][0-9]*))?/?")
# Explicitly bounded enrichment. Full catalogue pagination is separate.
ONWAVE_DETAIL_LIMIT = 800


def _normalize_path(path):
    # Decode percent-encoded unreserved ASCII only; retain reserved
    # characters such as encoded slash/question mark in their own form.
    def replace(match):
        char = chr(int(match[1], 16))
        if char.isascii() and (char.isalnum() or char in "-._~"):
            return char
        return "%" + match[1].upper()

    return re.sub(r"%([0-9A-Fa-f]{2})", replace, path)


class PublicReader:
    def __init__(self, client, importer, origin):
        self.origin = origin
        self.paced = PacedClient(client, load_policy(importer))
        response = self.paced.get(origin + "/robots.txt")
        if (
            response.status_code != 200
            or "<html" in response.text.lower()
            or not re.search(r"(?im)^user-agent:", response.text)
        ):
            raise ValueError("Cannot verify robots.txt")
        self.rules = []
        # Conservative subset of RFC 9309: apply every disallow in every
        # agent group, even when a more specific Allow could override it.
        # Match the raw path+query, not urlparse(rule), which loses a
        # literal question mark (e.g. /? incorrectly becomes /).
        for line in response.text.splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            if sep and key.strip().lower() == "disallow":
                value = value.strip()
                if not value:
                    continue
                if not value.startswith("/"):
                    raise ValueError("Unrecognized robots disallow rule")
                end = value.endswith("$")
                value = _normalize_path(value.removesuffix("$"))
                self.rules.append(
                    re.compile(
                        "^"
                        + re.escape(value).replace(r"\*", ".*")
                        + ("$" if end else "")
                    )
                )

    def check_url(self, url):
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or u.netloc != urlsplit(self.origin).netloc
            or u.fragment
        ):
            raise ValueError("Off-origin catalogue URL")
        path = u.path + ("?" + u.query if u.query else "")
        if any(r.search(_normalize_path(path)) for r in self.rules):
            raise ValueError("robots.txt disallows catalogue request")

    def get(self, url, *, accept="text/html,application/xml"):
        self.check_url(url)
        r = self.paced.get(url, headers={"Accept": accept})
        if r.status_code != 200 or len(r.content) > 10_000_000:
            raise ValueError("Unexpected catalogue response")
        return r


def _names(item, fields):
    names = project_names(item, fields)
    if not any(x["kind"] == "primary" for x in names):
        raise ValueError("Missing catalogue title")
    return names


def _russian_locale(names, fields):
    for claim in names:
        if claim["field"] in fields and re.search(r"[А-Яа-яЁё]", claim["name"]):
            claim["language"] = "ru"
    return names


def onwave_row(item, *, detail=False):
    native = positive_id(item.get("id"))
    if not native:
        raise ValueError("Invalid OnWave ID")
    names = _names(
        item,
        (
            ("title", "und", "primary"),
            ("originalTitle", "und", "original"),
            ("alternateTitle", "und", "alias"),
        ),
    )
    row = {
        "id": native,
        "title_names": _russian_locale(names, {"title", "alternateTitle"}),
    }
    # Card identity is independently verified from API id.
    add_observed(
        row, "onwave", native, ONWAVE + "/anime/" + native, "public_client_route"
    )
    if detail:
        if item.get("shikimoriId") not in (None, "", 0, "0"):
            ref = positive_id(item["shikimoriId"])
            if not ref:
                raise ValueError("Invalid OnWave Shikimori reference")
            row["shikimori"] = ref
        row["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return row


def fetch_onwave(client, url, previous=None):
    if url != ONWAVE + "/api/v1/catalog":
        raise ValueError("Unexpected OnWave endpoint")
    reader = PublicReader(client, "titles_onwave", ONWAVE)
    rows = {}
    total = per_page = None
    page = 1
    while True:
        payload = reader.get(
            url + "?page=" + str(page), accept="application/json"
        ).json()
        meta = payload["pagination"]
        items = payload["items"]
        if (
            type(meta.get("page")) is not int
            or meta["page"] != page
            or type(meta.get("perPage")) is not int
            or not 1 <= meta["perPage"] <= 500
            or type(meta.get("total")) is not int
            or not 1 <= meta["total"] <= 100000
            or not isinstance(items, list)
        ):
            raise ValueError("Invalid OnWave pagination")
        if total is None:
            total, per_page = meta["total"], meta["perPage"]
            pages = (total + per_page - 1) // per_page
            if pages > reader.paced.policy.max_requests - 1:
                raise ValueError("OnWave catalogue exceeds list request budget")
        if (total, per_page) != (meta["total"], meta["perPage"]) or len(items) != min(
            per_page, total - (page - 1) * per_page
        ):
            raise ValueError("Incomplete or changed OnWave catalogue")
        for item in items:
            row = onwave_row(item)
            if row["id"] in rows:
                raise ValueError("Duplicate OnWave ID")
            rows[row["id"]] = row
        if len(rows) == total:
            break
        page += 1
    prior = {r["id"]: r for r in previous or []}
    # Only reuse a previous detail when its observed primary title agrees.
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("detail_checked_at")
            and [x for x in old["title_names"] if x["kind"] == "primary"]
            == row["title_names"]
        ):
            rows[native] = old
    candidates = sorted(
        rows, key=lambda i: (rows[i].get("detail_checked_at", ""), int(i))
    )
    budget = min(
        ONWAVE_DETAIL_LIMIT, reader.paced.policy.max_requests - reader.paced.requests
    )
    for native in candidates[:budget]:
        # Only the public title endpoint, with no episode/player parameters.
        item = reader.get(
            ONWAVE + "/api/v1/anime/" + native, accept="application/json"
        ).json()
        row = onwave_row(item, detail=True)
        if row["id"] != native:
            raise ValueError("OnWave detail ID mismatch")
        if [x for x in row["title_names"] if x["kind"] == "primary"] != [
            x for x in rows[native]["title_names"] if x["kind"] == "primary"
        ]:
            raise ValueError("OnWave detail title mismatch")
        rows[native] = row
    return list(rows.values())


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.h2 = []
        self.links = []
        self.infos = []
        self.capture = None
        self.depth = 0
        self.info_depth = None
        self.span_depth = None
        self.span = []

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag == "a" and at.get("href"):
            self.links.append(at)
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
        self.depth += 1
        if "infos" in (at.get("class") or "").split():
            self.info_depth = self.depth
        if self.info_depth is not None and tag == "span" and self.span_depth is None:
            self.span_depth = self.depth
            self.span = []
        if tag in ("title", "h2") and self.capture is None:
            target = self.title if tag == "title" else self.h2
            if not target:
                self.capture = (self.depth, target)

    def handle_data(self, data):
        if self.capture:
            self.capture[1].append(data)
        if self.span_depth is not None:
            self.span.append(data)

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
        if self.capture and self.capture[0] >= self.depth:
            self.capture = None
        if self.span_depth is not None and self.span_depth >= self.depth:
            self.infos.append(" ".join("".join(self.span).split()))
            self.span_depth = None
        if self.info_depth is not None and self.info_depth >= self.depth:
            self.info_depth = None
        self.depth = max(0, self.depth - 1)


def vost_sitemap_row(url):
    u = urlsplit(url)
    match = VOST_PATH.fullmatch(u.path)
    if (
        u.scheme != "https"
        or u.netloc != urlsplit(VOST).netloc
        or u.query
        or u.fragment
        or not match
    ):
        raise ValueError("Invalid AnimeVost card")
    row = {"id": match[1], "slug": match[2], "title_names": []}
    add_observed(row, "animevost", row["id"], url, "sitemap")
    return row


def vost_row(url, html):
    row = vost_sitemap_row(url)
    page = Metadata()
    page.feed(html)
    # MALSync's title convention: localized / original [edition].
    title = " ".join("".join(page.title).split())
    m = re.fullmatch(r"(.+?)\s*/\s*(.+?)\s*\[[^\]]+\](?:.*)", title)
    if not m:
        raise ValueError("AnimeVost title markup not recognized")
    row["title_names"] = _names(
        {"localized": m[1], "original": m[2]},
        (("localized", "und", "primary"), ("original", "und", "original")),
    )
    _russian_locale(row["title_names"], {"localized"})
    row["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return row


def fetch_vost(client, url, previous=None):
    if url != VOST + "/sitemap.xml":
        raise ValueError("Unexpected AnimeVost endpoint")
    reader = PublicReader(client, "titles_animevost", VOST)
    body = reader.get(url).content
    if b"<!DOCTYPE" in body.upper():
        raise ValueError("Unsafe sitemap")
    root = ElementTree.fromstring(body)
    if root.tag.rsplit("}", 1)[-1] != "urlset":
        raise ValueError("Unexpected sitemap type")
    cards = {}
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] != "loc" or not node.text:
            continue
        address = node.text
        u = urlsplit(address)
        match = VOST_PATH.fullmatch(u.path)
        if (
            u.scheme == "https"
            and u.netloc == urlsplit(VOST).netloc
            and not u.query
            and not u.fragment
            and match
        ):
            if match[1] in cards and cards[match[1]] != address:
                raise ValueError("Conflicting AnimeVost IDs")
            cards[match[1]] = address
    if not cards:
        raise ValueError("AnimeVost sitemap contains no title IDs")
    rows = {native: vost_sitemap_row(address) for native, address in cards.items()}
    prior = {r["id"]: r for r in previous or []}
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("detail_checked_at")
            and old.get("title_urls") == row["title_urls"]
        ):
            rows[native] = old
    # Public sitemap is an independently complete ID discovery snapshot.
    # Detailed HTML was denied during the audit. Do not retry these pages by
    # default or infer names from slugs. A separate affirmative authorization
    # enables the bounded detail collector.
    if os.environ.get("MAPPINGS_ANIMEVOST_DETAILS_PERMISSION_CONFIRMED") != "1":
        logging.info("AnimeVost: %d sitemap IDs; detail requests disabled", len(rows))
        return list(rows.values())
    candidates = sorted(
        rows, key=lambda i: (rows[i].get("detail_checked_at", ""), int(i))
    )
    budget = min(800, reader.paced.policy.max_requests - reader.paced.requests)
    for native in candidates[:budget]:
        try:
            rows[native] = vost_row(cards[native], reader.get(cards[native]).text)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (401, 403, 429):
                raise
            logging.warning(
                "AnimeVost detail access denied or rate limited; stop detail collection"
            )
            break
        except ValueError:
            logging.warning(
                "AnimeVost detail markup or robots policy changed; stop detail collection"
            )
            break
    return list(rows.values())


def bsto_row(url, html):
    u = urlsplit(url)
    m = BS_PATH.fullmatch(u.path)
    if u.netloc != urlsplit(BSTO).netloc or not m or m[2]:
        raise ValueError("Invalid BS.to series card")
    page = Metadata()
    page.feed(html)
    # Do not import non-anime series; match the explicit genre section.
    genres = [
        page.infos[i + 1]
        for i, v in enumerate(page.infos[:-1])
        if v.rstrip(":") == "Genres"
    ]
    if not genres:
        raise ValueError("BS.to genre markup not recognized")
    if not any(re.search(r"\bAnime\b", v, re.I) for v in genres):
        return None
    title = " ".join("".join(page.h2).split())
    names = [v.strip() for v in title.split("|") if v.strip()]
    if not names:
        raise ValueError("Missing BS.to series title")
    row = {
        "id": m[1],
        "title_names": _names(
            {"title": names[0], "aliases": names[1:]},
            (("title", "und", "primary"), ("aliases", "und", "alias")),
        ),
    }
    add_observed(row, "bsto_series", m[1], url, "catalogue_page")
    for link in page.links:
        address = urljoin(BSTO, link["href"])
        loc = urlsplit(address)
        season = BS_PATH.fullmatch(loc.path)
        if (
            loc.scheme != "https"
            or loc.netloc != u.netloc
            or loc.query
            or loc.fragment
            or not season
            or season[1] != m[1]
            or not season[2]
        ):
            continue
        # No default season invented. Only explicit season-level links.
        native = m[1] + "?s=" + season[2]
        row.setdefault("external_references", {}).setdefault("bsto_season", []).append(
            native
        )
        add_observed(row, "bsto_season", native, address, "season_link")
    return row


def fetch_bsto(client, url):
    if url != BSTO + "/andere-serien":
        raise ValueError("Unexpected BS.to endpoint")
    reader = PublicReader(client, "titles_bsto", BSTO)
    page = Metadata()
    page.feed(reader.get(url).text)
    cards = {}
    for link in page.links:
        address = urljoin(BSTO, link["href"])
        u = urlsplit(address)
        m = BS_PATH.fullmatch(u.path)
        if (
            u.scheme == "https"
            and u.netloc == urlsplit(BSTO).netloc
            and not u.query
            and not u.fragment
            and m
            and not m[2]
        ):
            cards[m[1]] = address
    if (
        not cards
        or len(cards) > reader.paced.policy.max_requests - reader.paced.requests
    ):
        raise ValueError("BS.to catalogue empty or exceeds budget")
    rows = []
    for address in sorted(cards.values()):
        row = bsto_row(address, reader.get(address).text)
        if row:
            rows.append(row)
    if not rows:
        raise ValueError("No explicitly anime-tagged BS.to series")
    return rows
