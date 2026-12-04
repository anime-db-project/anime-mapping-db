"""Shared name projection helpers."""

from __future__ import annotations


import re
from anime_mapping_db.title_names import project_names


def _names(item, fields):
    names = project_names(item, fields)
    if not any(x["kind"] == "primary" for x in names):
        raise ValueError("Missing catalogue title")
    return names


def _russian_locale(names, fields):
    for claim in names:
        if claim["field"] in fields and re.search(r"[А-Яа-яЁё]", claim["name"]):
            claim["language"] = "ru"
    return names
