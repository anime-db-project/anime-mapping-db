"""Small GitHub metadata probes bound to the exact downloaded payload."""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx

from anime_mapping_db.pipeline.collection_failures import CollectionFailure

_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_REPO = re.compile(r"[A-Za-z0-9_.-]+")
_PROJECTED = frozenset({"titles_bangumi", "titles_soruly_chinese"})


@dataclass(frozen=True)
class Revision:
    token: str
    algorithm: str
    digest: str
    projected: bool = False


_active: ContextVar[Revision | None] = ContextVar("upstream_revision", default=None)


def _location(spec):
    u = urlsplit(spec.url)
    if u.scheme != "https" or u.query or u.fragment or u.username or u.password:
        return None
    parts = u.path.strip("/").split("/")
    if len(parts) < 4 or not all(_REPO.fullmatch(x) for x in parts[:2]):
        return None
    if u.netloc == "raw.githubusercontent.com":
        owner, repo, ref, *path = parts
        if (
            not _REPO.fullmatch(ref)
            or not path
            or any(x in {"", ".", ".."} for x in path)
        ):
            return None
        return ("blob", owner, repo, ref, "/".join(path))
    if u.netloc == "github.com" and len(parts) == 6 and parts[2] == "releases":
        if parts[3:5] == ["latest", "download"]:
            return ("asset", parts[0], parts[1], "latest", parts[5])
        if parts[3] == "download":
            return ("tag", parts[0], parts[1], parts[4], parts[5])
    return None


def supports(spec):
    return _location(spec) is not None


def _token(spec, *identity):
    data = json.dumps(
        ["github-dump-v1", spec.importer, spec.url, spec.checksum_url, *identity],
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(data.encode()).hexdigest()


def probe(spec, client):
    loc = _location(spec)
    if not loc:
        return None
    kind, owner, repo, ref, name = loc
    root = f"https://api.github.com/repos/{owner}/{repo}"
    if kind == "blob":
        # Walk nonrecursive trees: the API returns only names, hashes and
        # sizes, never a base64-encoded copy of the dump.
        tree_ref = ref
        segments = name.split("/")
        for index, part in enumerate(segments):
            r = client.get(root + "/git/trees/" + quote(tree_ref, safe=""))
            r.raise_for_status()
            value = r.json()
            if value.get("truncated") is not False:
                return None
            matches = [
                item for item in value.get("tree", []) if item.get("path") == part
            ]
            if len(matches) != 1:
                return None
            entry = matches[0]
            digest = entry.get("sha")
            if not isinstance(digest, str) or not _HEX40.fullmatch(digest):
                return None
            if index < len(segments) - 1:
                if entry.get("type") != "tree":
                    return None
                tree_ref = digest
            elif entry.get("type") != "blob" or entry.get("mode") not in {
                "100644",
                "100755",
            }:
                return None
        # The Bangumi pointer is tiny but must pin an archive checksum;
        # verify its exact bytes before trusting it.
        if spec.importer == "titles_bangumi":
            if (
                not isinstance(entry.get("size"), int)
                or not 1 <= entry["size"] <= 65536
            ):
                return None
            pointer_response = client.get(spec.url)
            pointer_response.raise_for_status()
            raw = pointer_response.content
            h = hashlib.sha1(usedforsecurity=False)
            h.update(f"blob {len(raw)}\0".encode())
            h.update(raw)
            if h.hexdigest() != digest:
                return None
            pointer = json.loads(raw)
            if not isinstance(pointer.get("digest"), str) or not re.fullmatch(
                r"sha256:[0-9a-f]{64}", pointer["digest"]
            ):
                return None
        return Revision(
            _token(spec, "blob", digest),
            "git-blob",
            digest,
            spec.importer in _PROJECTED,
        )
    route = (
        "/releases/latest"
        if kind == "asset"
        else "/releases/tags/" + quote(ref, safe="")
    )
    r = client.get(root + route)
    r.raise_for_status()
    release = r.json()
    if release.get("draft") or release.get("prerelease") and kind == "asset":
        return None
    if kind == "tag" and release.get("tag_name") != ref:
        return None
    matches = [
        a
        for a in release.get("assets", [])
        if a.get("name") == name and a.get("state") == "uploaded"
    ]
    if len(matches) != 1:
        return None
    asset = matches[0]
    digest = asset.get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        return None
    checksum_identity = None
    if spec.checksum_url:
        # Existing configured checksum asset must remain unchanged too.
        checksum = urlsplit(spec.checksum_url)
        if (
            checksum.netloc != "github.com"
            or checksum.path.rsplit("/", 1)[0]
            != urlsplit(spec.url).path.rsplit("/", 1)[0]
        ):
            return None
        matches = [
            a
            for a in release.get("assets", [])
            if a.get("name") == checksum.path.rsplit("/", 1)[1]
            and a.get("state") == "uploaded"
        ]
        if len(matches) != 1:
            return None
        checksum_identity = [
            matches[0].get(k) for k in ("id", "digest", "updated_at", "size")
        ]
    identity = [asset.get(k) for k in ("id", "digest", "updated_at", "size")]
    return Revision(
        _token(
            spec,
            "asset",
            release.get("id"),
            release.get("tag_name"),
            identity,
            checksum_identity,
        ),
        "sha256",
        digest[7:],
    )


def discover(spec):
    """Metadata unavailability is not proof of an unchanged dump."""
    if not supports(spec):
        return None
    try:
        with httpx.Client(
            timeout=15,
            follow_redirects=False,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "anime-mapping-db/0.4",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        ) as client:
            return probe(spec, client)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        return None


@contextmanager
def verifying(revision):
    reset = _active.set(revision)
    try:
        yield
    finally:
        _active.reset(reset)


def _hash(revision, size):
    if revision.algorithm == "git-blob":
        h = hashlib.sha1(usedforsecurity=False)
        h.update(f"blob {size}\0".encode())
        return h
    return hashlib.sha256()


def verify_projected_bytes(data):
    revision = _active.get()
    if revision is not None and revision.projected:
        h = _hash(revision, len(data))
        h.update(data)
        if h.hexdigest() != revision.digest:
            raise CollectionFailure("upstream_revision_changed")


def verify_file(path, revision):
    if revision is None or revision.projected:
        return
    h = _hash(revision, path.stat().st_size)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    if h.hexdigest() != revision.digest:
        raise CollectionFailure("upstream_revision_changed")
