"""VoirAnime: bounded, resumable discovery of public title cards."""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urljoin, urlsplit

from anime_mapping_db.collectors._catalogue_discovery import (
    cards_from_urls,
    enrich,
    page_data,
    row_for,
)
from anime_mapping_db.collectors._public_http import PublicReader
from anime_mapping_db.pipeline.collection_failures import (
    CollectionFailure,
    PartialCatalogue,
    recoverable_interruption,
)

ORIGIN = "https://voiranime.cx"
DIRECTORY = ORIGIN + "/liste-danimes/"
CARD_PATTERN = "/anime/([A-Za-z0-9_][A-Za-z0-9_-]{0,240})/?"
_PAGE = re.compile(r"/liste-danimes/page/([1-9][0-9]*)/?")
_CHECKPOINT = "_voiranime_discovery_checkpoint"
_MAX_PAGE = 2000
_PAGE_BUDGET = 150


def page_number(url):
    if not isinstance(url, str):
        return None
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc != "voiranime.cx" or u.query or u.fragment:
        return None
    if u.path == "/liste-danimes/":
        return 1
    match = _PAGE.fullmatch(u.path)
    if match and 2 <= int(match[1]) <= _MAX_PAGE:
        return int(match[1])
    return None


def read_page(reader, address):
    number = page_number(address)
    if number is None:
        raise CollectionFailure("pagination_invalid")
    page = page_data(reader.get(address).text)
    urls = [urljoin(address, a["href"]) for a in page.links]
    cards = cards_from_urls(urls, ORIGIN, CARD_PATTERN)
    if not cards:
        raise CollectionFailure("pagination_invalid")
    explicit = {
        urljoin(address, a["href"])
        for a in page.links
        if "next" in (a.get("rel") or "").split()
    }
    if explicit and (
        len(explicit) != 1 or page_number(next(iter(explicit))) != number + 1
    ):
        raise CollectionFailure("pagination_invalid")
    candidates = {u for u in urls if page_number(u) == number + 1}
    if not explicit and len(candidates) > 1:
        raise CollectionFailure("pagination_invalid")
    nxt = next(iter(explicit or candidates), None)
    if not nxt and any((page_number(u) or 0) > number for u in urls):
        raise CollectionFailure("pagination_invalid")
    fingerprint = hashlib.sha256(
        json.dumps(sorted(cards.items()), separators=(",", ":")).encode()
    ).hexdigest()
    return cards, nxt, fingerprint


def fetch_titles(client, url, previous=None, target=None):
    if url != DIRECTORY:
        raise ValueError("Unexpected VoirAnime catalogue endpoint")
    reader = PublicReader(client, "titles_voiranime", ORIGIN)
    reader.paced.rate_limit_budget = 2
    rows = {r["id"]: dict(r) for r in previous or []}
    checkpoints = [r.pop(_CHECKPOINT) for r in rows.values() if _CHECKPOINT in r]
    state = checkpoints[0] if len(checkpoints) == 1 else None
    if not isinstance(state, dict) or (
        type(state.get("page")) is not int
        or not 1 <= state["page"] < _MAX_PAGE
        or page_number(state.get("url") or "") != state["page"]
        or not re.fullmatch(r"[a-f0-9]{64}", str(state.get("fingerprint", "")))
    ):
        state = None
    cards = {}
    current = DIRECTORY
    visited = 0
    last_fingerprint = None
    if state:
        # Re-read the boundary rather than trust an offset from an old
        # snapshot. If it moved, start a new pass and retain observed IDs.
        boundary, nxt, fingerprint = read_page(reader, state["url"])
        if fingerprint == state["fingerprint"] and nxt:
            cards.update(boundary)
            current = nxt
            last_fingerprint = fingerprint
        else:
            state = None
    failure = None
    while current:
        if (
            visited >= _PAGE_BUDGET
            or reader.paced.requests >= reader.paced.policy.max_requests - 50
        ):
            failure = CollectionFailure("request_budget")
            break
        try:
            page_cards, nxt, fingerprint = read_page(reader, current)
            if fingerprint == last_fingerprint:
                raise CollectionFailure("pagination_invalid")
        except Exception as exc:
            if not (
                recoverable_interruption(exc) or isinstance(exc, CollectionFailure)
            ):
                raise
            if not cards and not state:
                raise
            failure = exc
            break
        cards.update(page_cards)
        visited += 1
        last_fingerprint = fingerprint
        state = {
            "page": page_number(current),
            "url": current,
            "fingerprint": fingerprint,
        }
        current = nxt
    if not cards:
        raise ValueError("Empty VoirAnime catalogue")
    # Discovery alone is valid evidence of a native card URL. Do not fetch
    # details after a server/network refusal; preserve what was already read.
    if failure and not (
        isinstance(failure, CollectionFailure) and failure.reason == "request_budget"
    ):
        for native, address in cards.items():
            row = row_for("voiranime", native, address, field="catalogue_page")
            if rows.get(native, {}).get("title_urls") != row.get("title_urls"):
                rows[native] = row
            else:
                rows.setdefault(native, row)
    else:
        # Include the observed URLs from the earlier pages, not only the
        # current discovery chunk, so old missing names can be filled too.
        for native, old in rows.items():
            for claim in old.get("title_urls", []):
                if claim.get("provider") != "voiranime" or claim.get("id") != native:
                    continue
                address = claim.get("url")
                if (
                    isinstance(address, str)
                    and cards_from_urls([address], ORIGIN, CARD_PATTERN).get(native)
                    == address
                ):
                    cards.setdefault(native, address)
        try:
            fresh = enrich(
                reader,
                "voiranime",
                cards,
                list(rows.values()),
                "catalogue_page",
                report_failure=True,
            )
        except PartialCatalogue as exc:
            fresh = exc.rows
            # A detail failure is more informative than the planned page
            # budget stop. A completed directory pass needs no next-page state.
            if failure is None:
                state = None
            failure = exc
        rows.update((row["id"], row) for row in fresh)
    if failure:
        if state:
            rows[min(rows)][_CHECKPOINT] = state
        raise PartialCatalogue(list(rows.values()), failure)
    # This is cumulative observation, not a deletion-authoritative inventory.
    return list(rows.values())
