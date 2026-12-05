"""Shared public HTTP transport and robots-policy parsing."""

from __future__ import annotations


import re
import logging
from anime_mapping_db.config.robots_permissions import permits_metadata_url
from urllib.parse import urlsplit
from anime_mapping_db.collectors.crawler_policy import PacedClient, load_policy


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
        self.importer = importer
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
                if not value.startswith(("/", "*")):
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
            if not permits_metadata_url(self.importer, self.origin, url):
                raise ValueError("robots.txt disallows catalogue request")
            if not getattr(self, "_permission_logged", False):
                logging.info(
                    "Using operator-authorized metadata routes for %s", self.importer
                )
                self._permission_logged = True

    def get(self, url, *, accept="text/html,application/xml"):
        self.check_url(url)
        r = self.paced.get(url, headers={"Accept": accept})
        if r.status_code != 200:
            raise ValueError("Unexpected catalogue response")
        if len(r.content) > 10_000_000:
            from anime_mapping_db.pipeline.collection_failures import CollectionFailure

            raise CollectionFailure("response_size_limit")
        return r


def applicable_disallows(body, agent, *, allowed_wildcard_rule=None):
    """Combine all wildcard and matching named groups, conservatively.

    The stdlib robot parser returns the first matching wildcard group rather
    than combining multiple wildcard groups. Cloudflare-managed robots may
    contain an initial Allow group followed by site-specific restrictions.
    Keep all applicable Disallow rules, even if an Allow could override them.
    A caller may explicitly supply one authorized wildcard rule. Named-agent
    and more specific rules remain in force.
    """
    if "<html" in body.lower():
        raise ValueError("Invalid robots document")
    groups = []
    agents, rules, has_rules = [], [], False
    for line in body.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if has_rules:
                groups.append((agents, rules))
                agents, rules, has_rules = [], [], False
            if value:
                agents.append(value.lower())
        elif key in {"allow", "disallow"} and agents:
            has_rules = True
            if key == "disallow" and value:
                if not value.startswith(("/", "*")):
                    raise ValueError("Unrecognized robots rule")
                rules.append(value)
    if agents:
        groups.append((agents, rules))
    if not groups:
        raise ValueError("Cannot verify robots.txt")
    ua = agent.lower()
    result = []
    for agents, rules in groups:
        if not any(a == "*" or a in ua for a in agents):
            continue
        for rule in rules:
            if (
                allowed_wildcard_rule is not None
                and set(agents) == {"*"}
                and rule == allowed_wildcard_rule
            ):
                continue
            end = rule.endswith("$")
            value = _normalize_path(rule.removesuffix("$"))
            result.append(
                re.compile(
                    "^" + re.escape(value).replace(r"\*", ".*") + ("$" if end else "")
                )
            )
    return result


class CatalogueReader(PublicReader):
    def __init__(self, client, importer, origin):
        self.origin = origin
        self.importer = importer
        self.paced = PacedClient(client, load_policy(importer))
        response = self.paced.get(origin + "/robots.txt")
        if response.status_code != 200 or len(response.content) > 1_000_000:
            raise ValueError("Cannot verify robots.txt")
        self.robots_body = response.text
        self.agent = client.headers.get("User-Agent", "")
        self.rules = applicable_disallows(self.robots_body, self.agent)
