"""bangumi source catalogue and metadata projection."""

from __future__ import annotations

import hashlib
import zipfile
import json
import re
import tempfile
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    user_agent,
)
from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.collectors._title_common import (
    _row,
    validate_catalogue,
    _add,
    _download_dump,
)


def _bangumi_aliases(infobox: object) -> list[str]:
    if not isinstance(infobox, str):
        return []
    block = re.search(r"(?m)^\|别名\s*=\s*(\{[^}]*\}|[^\r\n]*)", infobox)
    if not block:
        return []
    value = block[1].strip()
    if value.startswith("{"):
        return [
            part.rsplit("|", 1)[-1].strip()
            for part in re.findall(r"\[([^\]\r\n]+)\]", value)
        ]
    return [value]


def project_bangumi(item: dict) -> dict:
    return _row(
        "bangumi",
        item.get("id"),
        project_names(
            {**item, "aliases": _bangumi_aliases(item.get("infobox"))},
            (
                ("name", "und", "original"),
                ("name_cn", "zh-Hans", "primary"),
                ("aliases", "und", "alias"),
            ),
        ),
    )


def fetch_bangumi(client: httpx.Client, url: str, target: Path) -> list[dict]:
    info = client.get(url)
    info.raise_for_status()
    asset = info.json()
    address = asset["browser_download_url"]
    if not re.fullmatch(
        r"https://github\.com/bangumi/Archive/releases/download/archive/dump-[0-9TZ.\-]+\.zip",
        address,
    ):
        raise ValueError("Invalid Bangumi archive address")
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        archive = Path(directory) / "bangumi.zip"
        # Public GitHub release assets redirect to the GitHub asset CDN.
        with httpx.Client(
            timeout=client.timeout,
            follow_redirects=True,
            headers={"User-Agent": user_agent()},
        ) as download:
            _download_dump(download, address, archive)
        if asset.get("digest"):
            with archive.open("rb") as handle:
                digest = "sha256:" + hashlib.file_digest(handle, "sha256").hexdigest()
            if digest != asset["digest"]:
                raise ValueError("Bangumi archive checksum mismatch")
        rows = {}
        with zipfile.ZipFile(archive) as zipped:
            entries = [
                entry
                for entry in zipped.infolist()
                if Path(entry.filename).name == "subject.jsonlines"
            ]
            if len(entries) != 1 or entries[0].file_size > 3 * 1024**3:
                raise ValueError("Unexpected Bangumi subject archive")
            with zipped.open(entries[0]) as stream:
                for line in stream:
                    item = json.loads(line)
                    if item.get("type") == 2:
                        _add(rows, project_bangumi(item))
        return validate_catalogue(list(rows.values()))


def fetch_titles(client, url, previous=None, target=None):
    return fetch_bangumi(client, url, target)
