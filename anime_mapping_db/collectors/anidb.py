"""anidb source catalogue and metadata projection."""

from __future__ import annotations

import gzip
import tempfile
from pathlib import Path
from xml.etree.ElementTree import iterparse


from anime_mapping_db.title_names import (
    clean_name,
)

from anime_mapping_db.collectors._title_common import (
    language_tag,
    _row,
    validate_catalogue,
    _add,
    _download_dump,
)

_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def parse_anidb(path: Path) -> list[dict]:
    rows = {}
    with gzip.open(path, "rb") as handle:
        for _, anime in iterparse(handle, events=("end",)):
            if anime.tag != "anime":
                continue
            names = []
            for title in anime.findall("title"):
                name = clean_name(title.text)
                if name is None:
                    continue
                kind = title.get("type", "syn")
                names.append(
                    {
                        "name": name,
                        "language": language_tag(title.get(_XML_LANG)),
                        "kind": "primary" if kind in ("main", "official") else "alias",
                        "field": "title:" + kind,
                    }
                )
            _add(rows, _row("anidb", anime.get("aid"), names))
            anime.clear()
    return validate_catalogue(list(rows.values()))


def fetch_titles(client, url, previous=None, target=None):
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        first = Path(tmp) / "titles.gz"
        _download_dump(client, url, first)
        return parse_anidb(first)
