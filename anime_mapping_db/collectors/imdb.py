"""imdb source catalogue and metadata projection."""

from __future__ import annotations

import csv
import gzip
import tempfile
from pathlib import Path


from anime_mapping_db.title_names import (
    clean_name,
    project_names,
)

from anime_mapping_db.collectors._title_common import (
    language_tag,
    _row,
    validate_catalogue,
    _add,
    known_ids,
    _download_dump,
)

_AKAS = "https://datasets.imdbws.com/title.akas.tsv.gz"


def parse_imdb(basics: Path, akas: Path, ids: set[str]) -> list[dict]:
    rows = {}
    with gzip.open(basics, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if not {"tconst", "primaryTitle", "originalTitle"}.issubset(
            reader.fieldnames or []
        ):
            raise ValueError("IMDb title.basics schema mismatch")
        for item in reader:
            if item.get("tconst") not in ids:
                continue
            names = project_names(
                {key: value for key, value in item.items() if value != r"\N"},
                (
                    ("primaryTitle", "und", "primary"),
                    ("originalTitle", "und", "original"),
                ),
            )
            _add(rows, _row("imdb", item["tconst"], names))
    with gzip.open(akas, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        if not {"titleId", "title", "language", "isOriginalTitle"}.issubset(
            reader.fieldnames or []
        ):
            raise ValueError("IMDb title.akas schema mismatch")
        for item in reader:
            if item.get("titleId") not in rows:
                continue
            name = clean_name(item.get("title"))
            if not name or name == r"\N":
                continue
            rows[item["titleId"]]["title_names"].append(
                {
                    "name": name,
                    "language": language_tag(item.get("language")),
                    "kind": "original"
                    if item.get("isOriginalTitle") == "1"
                    else "alias",
                    "field": "title.akas:title",
                }
            )
    return validate_catalogue(list(rows.values()))


def fetch_titles(client, url, previous=None, target=None):
    ids = known_ids("imdb")
    if not ids:
        raise ValueError("No known anime-associated IMDb IDs")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        first = Path(tmp) / "titles.gz"
        second = Path(tmp) / "akas.gz"
        _download_dump(client, url, first)
        _download_dump(client, _AKAS, second)
        return parse_imdb(first, second, ids)
