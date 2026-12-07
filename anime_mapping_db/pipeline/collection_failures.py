"""Non-sensitive collection failure categories for persistent health reports."""

from __future__ import annotations

import socket
import httpx


class CollectionFailure(RuntimeError):
    """Known, sanitized failure from a collector."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def classify_failure(exc: Exception) -> dict:
    result = {"exception": type(exc).__name__, "reason": "collector_error"}
    if isinstance(exc, PartialCatalogue):
        return exc.failure
    if isinstance(exc, CollectionFailure):
        result["reason"] = exc.reason
    elif isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        result["http_status"] = code
        result["reason"] = {
            400: "request_rejected",
            401: "authentication_required",
            403: "access_denied",
            404: "endpoint_not_found",
            429: "rate_limited",
        }.get(code, "upstream_error" if code >= 500 else "http_error")
    elif isinstance(exc, httpx.TimeoutException):
        result["reason"] = "timeout"
    elif isinstance(exc, (httpx.ConnectError, socket.gaierror)):
        cause = exc
        while cause is not None:
            if isinstance(cause, socket.gaierror):
                result["reason"] = "dns_failure"
                break
            cause = cause.__cause__
        else:
            result["reason"] = "connection_error"
    elif isinstance(exc, httpx.TransportError):
        result["reason"] = "transport_error"
    else:
        message = str(exc).casefold()
        for fragment, reason in (
            ("robots.txt disallows", "robots_denied"),
            ("robots disallow", "robots_invalid"),
            ("robots.txt", "robots_unverified"),
            ("robots rule", "robots_unverified"),
            ("maxlag", "upstream_busy"),
            ("pagination", "pagination_invalid"),
            ("duplicate ids across", "pagination_invalid"),
            ("request budget", "request_budget"),
            ("identity mismatch", "identity_mismatch"),
            ("unexpected catalogue response", "response_invalid"),
            ("telegram metadata collection stopped", "telegram_error"),
        ):
            if fragment in message:
                result["reason"] = reason
                break
    return result


# Only incremental, independently verified metadata catalogues may expose a
# partial snapshot. A full catalogue failure still retains its old snapshot.
INCREMENTAL_PARTIAL_IMPORTERS = frozenset(
    {
        "titles_anilist",
        "titles_anisearch",
        "titles_voiranime",
        "titles_animezone",
        "titles_tsukuyomi",
        "titles_simkl",
        "titles_tmdb_movie",
        "titles_tmdb_tv",
        "titles_hikka",
        "titles_onwave",
        "titles_animevost",
        "titles_anixart",
    }
)


class PartialCatalogue(RuntimeError):
    def __init__(self, rows: list[dict], cause: Exception):
        self.rows = rows
        self.failure = classify_failure(cause)
        super().__init__("Validated incremental collection interrupted")


def recoverable_interruption(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)
