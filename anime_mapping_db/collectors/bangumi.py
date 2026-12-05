"""bangumi source catalogue and metadata projection."""

from __future__ import annotations

import hashlib
from decimal import Decimal, InvalidOperation
import zipfile
import json
import re
import tempfile
from pathlib import Path

import httpx

from anime_mapping_db.collectors.crawler_policy import (
    user_agent,
)
from anime_mapping_db.work_catalogue import related, make_facts
from anime_mapping_db.native_ids import positive_id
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


_EPISODE_TYPES = {
    0: "has_episode",
    1: "has_special",
    2: "has_opening",
    3: "has_ending",
    4: "has_trailer",
    5: "has_music_video",
    6: "has_other",
}


def project_archive_structure(zipped, rows):
    """Read published archive members only; filter by the anime subjects already loaded."""
    for filename in ("episode.jsonlines", "subject-relations.jsonlines"):
        entries = [
            entry
            for entry in zipped.infolist()
            if Path(entry.filename).name == filename
        ]
        if not entries:
            continue  # historical archive compatibility
        if len(entries) != 1 or entries[0].file_size > 3 * 1024**3:
            raise ValueError("Invalid Bangumi structure archive member")
        with zipped.open(entries[0]) as stream:
            for line in stream:
                item = json.loads(line)
                parent = positive_id(item.get("subject_id"))
                if parent not in rows:
                    continue
                row = rows[parent]
                if filename == "episode.jsonlines":
                    episode = positive_id(item.get("id"))
                    code = item.get("type")
                    if not episode or type(code) is not int or code < 0:
                        raise ValueError("Invalid Bangumi episode identity")
                    try:
                        number = Decimal(str(item.get("sort")))
                        position = (
                            format(number, "f")
                            if number.is_finite() and abs(number) < 10**9
                            else ""
                        )
                        if len(position) > 20:
                            position = ""
                    except (InvalidOperation, ValueError):
                        position = ""
                    names = project_names(
                        item,
                        (
                            ("name", "und", "original"),
                            ("name_cn", "zh-Hans", "primary"),
                        ),
                    )
                    related(
                        row,
                        "bangumi_episode",
                        episode,
                        _EPISODE_TYPES.get(code, "has_other"),
                        f"episode.type.{code}",
                        position=position,
                        names=names,
                    )
                else:
                    target = positive_id(item.get("related_subject_id"))
                    code = item.get("relation_type")
                    if (
                        target in rows
                        and target != parent
                        and type(code) is int
                        and 0 <= code <= 99999
                    ):
                        related(
                            row,
                            "bangumi",
                            target,
                            f"bangumi_relation_{code}",
                            "subject-relations.relation_type",
                        )


def fetch_bangumi(client: httpx.Client, url: str, target: Path) -> list[dict]:
    info = client.get(url)
    info.raise_for_status()
    from anime_mapping_db.pipeline.upstream_versions import verify_projected_bytes

    verify_projected_bytes(info.content)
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
