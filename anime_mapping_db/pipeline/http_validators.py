"""Conditional requests for audited single-file catalogue projections.

Only a successful validated projection may publish the response validator.
Multi-file and seed-dependent projections are deliberately excluded.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import re


URL = "https://anidb.net/api/anime-titles.xml.gz"
_ETAG = re.compile(r'"[\x21\x23-\x7e]{1,250}"')


def supports_http(spec):
    return spec.importer == "titles_anidb" and spec.url == URL


def validated(value):
    if not isinstance(value, dict) or set(value) != {"kind", "value"}:
        return None
    kind, token = value["kind"], value["value"]
    if not isinstance(token, str):
        return None
    if kind == "etag" and _ETAG.fullmatch(token):
        return {"kind": kind, "value": token}
    if (
        kind == "last_modified"
        and len(token) <= 64
        and not any(ord(c) < 32 or ord(c) > 126 for c in token)
    ):
        try:
            if parsedate_to_datetime(token).utcoffset() is not None:
                return {"kind": kind, "value": token}
        except (ValueError, TypeError, OverflowError):
            pass
    return None


@dataclass
class Session:
    prior: dict | None
    observed: dict | None = None


class UnchangedHTTP(Exception):
    """The configured exact endpoint returned 304 for a saved validator."""


_active = ContextVar("http_dump_validator", default=None)


@contextmanager
def checking(spec, prior):
    session = Session(validated(prior)) if supports_http(spec) else None
    reset = _active.set(session)
    try:
        yield session
    finally:
        _active.reset(reset)


def request_headers(url):
    session = _active.get()
    if url != URL or not session or not session.prior:
        return {}
    prior = session.prior
    header = "If-None-Match" if prior["kind"] == "etag" else "If-Modified-Since"
    return {header: prior["value"]}


def observe(url, response):
    session = _active.get()
    if session is None or url != URL or str(response.url) != URL:
        return
    if response.status_code == 304:
        # A nonconditional 304 is not a successful download.
        if not session.prior:
            return
        header = "etag" if session.prior["kind"] == "etag" else "last-modified"
        if (
            header in response.headers
            and response.headers[header] != session.prior["value"]
        ):
            raise ValueError("HTTP 304 validator disagrees with request")
        raise UnchangedHTTP()
    if response.status_code == 200:
        session.observed = validated(
            {"kind": "etag", "value": response.headers.get("etag")}
        ) or validated(
            {"kind": "last_modified", "value": response.headers.get("last-modified")}
        )
