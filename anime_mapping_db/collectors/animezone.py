"""AnimeZone mixed anime/manga inventory: classify observed cards before use."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import httpx

from anime_mapping_db.catalogue_quality import ANIMEZONE_CATEGORIES, animezone_admitted
from anime_mapping_db.collectors._catalogue_discovery import (
    discover_sitemap_cards,
    row_for,
)
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.collectors._title_common import language_tag
from anime_mapping_db.native_ids import positive_id
from anime_mapping_db.pipeline.collection_failures import (
    PartialCatalogue,
    CollectionFailure,
)
from anime_mapping_db.title_names import project_names
from anime_mapping_db.title_urls import parse_card_id

ORIGIN = "https://animezone.pl"
SITEMAP_PATTERN = r"/sitemap-series-\d+\.xml\.gz"
CARD_PATTERN = r"/(?:pl|en)/series/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"
CLASSIFICATION_LIMIT = 50


class StateParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []
        self.count = 0
        self.active = False

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("id") == "ng-state":
            self.count += 1
            self.active = True

    def handle_data(self, data):
        if self.active:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False


def single_serie(body, native):
    parser = StateParser()
    parser.feed(body)
    if parser.count != 1:
        raise ValueError("Missing or duplicate AnimeZone state")
    state = json.loads("".join(parser.parts))
    if not isinstance(state, dict):
        raise ValueError("Invalid AnimeZone state")
    matches = []
    for key, entry in state.items():
        if not key.startswith("graphql:public:resolve:") or not isinstance(entry, dict):
            continue
        envelope = json.loads(key.removeprefix("graphql:public:resolve:"))
        if not isinstance(envelope, dict) or envelope.get("variables") != {
            "slug": native
        }:
            continue
        data = entry.get("data")
        item = data.get("singleSerie") if isinstance(data, dict) else None
        if isinstance(item, dict):
            matches.append(item)
    if len(matches) != 1 or matches[0].get("slug") != native:
        raise ValueError("AnimeZone card identity mismatch")
    return matches[0]


def explicit_reference(url):
    # The site uses the older AniDB card URL and MAL's titled-card form.
    # Require exact source domains, anime paths and unambiguous parameters.
    if not isinstance(url, str):
        return None
    try:
        u = urlsplit(url)
    except ValueError:
        return None
    if u.scheme != "https" or u.username or u.password or u.fragment:
        return None
    if u.netloc in {"myanimelist.net", "www.myanimelist.net"} and not u.query:
        match = re.fullmatch(r"/anime/([1-9][0-9]*)(?:/[^/]+)?/?", u.path)
        if match:
            return ("mal", match[1])
    if u.netloc in {"anidb.net", "www.anidb.net"} and u.path == "/perl-bin/animedb.pl":
        q = parse_qs(u.query, keep_blank_values=True)
        if set(q) == {"show", "aid"} and q["show"] == ["anime"] and len(q["aid"]) == 1:
            if value := positive_id(q["aid"][0]):
                return ("anidb", value)
    pair = parse_card_id(url)
    return (
        pair
        if pair and pair[0] in {"mal", "anidb", "anilist", "shikimori", "kitsu"}
        else None
    )


def project_card(native, address, body):
    item = single_serie(body, native)
    category = item.get("category")
    category = category.get("slug") if isinstance(category, dict) else None
    kind, typename = item.get("kind"), item.get("__typename")
    row = row_for("animezone", native, address, field="sitemap")
    row["catalogue_scope"] = {
        "version": 1,
        "kind": kind if isinstance(kind, str) else None,
        "typename": typename if isinstance(typename, str) else None,
        "category": category if isinstance(category, str) else None,
    }
    row["scope_checked_at"] = datetime.now(timezone.utc).isoformat()
    # Do not publish the names, references or facts of readable or
    # unverified-format media, even if they look like known anime.
    if (
        kind != "WATCHABLE"
        or typename != "SerieWatchable"
        or not isinstance(category, str)
        or category not in ANIMEZONE_CATEGORIES
    ):
        return row
    native_lang = item.get("nativeLanguage")
    native_lang = (
        language_tag(native_lang.get("code"))
        if isinstance(native_lang, dict)
        else "und"
    )
    row["title_names"] = project_names(
        {
            "singleSerie." + key: item.get(key)
            for key in ("title", "subtitle", "nativeTitle", "synonyms")
        },
        (
            ("singleSerie.title", "und", "primary"),
            ("singleSerie.subtitle", "und", "alias"),
            ("singleSerie.nativeTitle", native_lang, "original"),
            ("singleSerie.synonyms", "und", "alias"),
        ),
    )
    if not animezone_admitted(row):
        raise ValueError("Missing verified AnimeZone primary title")
    refs = {}
    links = item.get("externalLinks")
    if isinstance(links, list):
        for link in links:
            if not isinstance(link, dict):
                continue
            pair = explicit_reference(link.get("url"))
            if pair:
                refs.setdefault(pair[0], set()).add(pair[1])
    if refs:
        row["external_references"] = {p: sorted(values) for p, values in refs.items()}
    return row


def fetch_titles(client, url, previous=None, target=None):
    if url != ORIGIN + "/sitemap.xml":
        raise ValueError("Unexpected AnimeZone catalogue endpoint")
    reader = PublicReader(client, "titles_animezone", ORIGIN)
    reader.paced.rate_limit_budget = 2
    cards = discover_sitemap_cards(
        reader, url, origin=ORIGIN, subpattern=SITEMAP_PATTERN, pattern=CARD_PATTERN
    )
    prior = {row["id"]: row for row in previous or []}
    rows = {
        native: row_for("animezone", native, address, field="sitemap")
        for native, address in cards.items()
    }
    for native, row in rows.items():
        old = prior.get(native)
        if (
            old
            and old.get("title_urls") == row.get("title_urls")
            and isinstance(old.get("catalogue_scope"), dict)
            and old["catalogue_scope"].get("version") == 1
            and old.get("scope_checked_at")
        ):
            rows[native] = old
    # Classification is independent of collection and always uses the same
    # observed URL. Old generic h1 rows do not count as classified.
    pending = sorted(
        rows, key=lambda native: (rows[native].get("scope_checked_at", ""), native)
    )
    budget = max(
        0,
        min(
            CLASSIFICATION_LIMIT,
            reader.paced.policy.max_requests - reader.paced.requests,
        ),
    )
    failure = None
    for native in pending[:budget]:
        try:
            response = reader.get(cards[native])
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {404, 410}:
                # An obsolete sitemap link is not a title and must not
                # starve the rest of the queue.
                row = row_for("animezone", native, cards[native], field="sitemap")
                row["scope_checked_at"] = datetime.now(timezone.utc).isoformat()
                row["catalogue_scope"] = {
                    "version": 1,
                    "kind": None,
                    "typename": None,
                    "category": None,
                    "status": "missing_card",
                }
                rows[native] = row
                continue
            failure = exc
            break
        except (ValueError, httpx.HTTPError, CollectionFailure) as exc:
            # Stop on refusal rather than attempting alternate routes.
            failure = exc
            break
        try:
            rows[native] = project_card(native, cards[native], response.text)
        except (ValueError, TypeError, KeyError) as exc:
            # A malformed individual card is not evidence that it is anime.
            # Retain earlier verified metadata; rotate failed unchecked cards.
            logging.warning("AnimeZone invalid card metadata: %s", type(exc).__name__)
            if not animezone_admitted(rows[native]):
                rows[native]["scope_checked_at"] = datetime.now(
                    timezone.utc
                ).isoformat()
                rows[native]["catalogue_scope"] = {
                    "version": 1,
                    "kind": None,
                    "typename": None,
                    "category": None,
                }
            failure = CollectionFailure("response_invalid")
    if failure:
        raise PartialCatalogue(list(rows.values()), failure) from None
    return list(rows.values())
