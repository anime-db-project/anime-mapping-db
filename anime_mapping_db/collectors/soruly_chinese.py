"""soruly_chinese source catalogue and metadata projection."""

from __future__ import annotations


from anime_mapping_db.title_names import (
    project_names,
)

from anime_mapping_db.collectors._title_common import _row, validate_catalogue


def project_soruly_chinese(payload: object) -> list[dict]:
    """The Chinese field is a locale, not a guarantee of script or language."""
    import unicodedata

    if not isinstance(payload, list) or not payload:
        raise ValueError("Empty soruly catalogue")
    rows = []
    for item in payload:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("title"), str)
            or not isinstance(item.get("synonyms"), list)
            or not all(isinstance(v, str) for v in item["synonyms"])
        ):
            raise ValueError("Invalid soruly title row")
        names = project_names(
            item, (("title", "und", "primary"), ("synonyms", "und", "alias"))
        )
        for claim in names:
            text = claim["name"]
            # Chinese locale supplies context for Han text; Latin-only titles
            # or explicit kana/Hangul remain unlabelled for inference.
            letters = [
                unicodedata.name(ch, "")
                for ch in text
                if unicodedata.category(ch).startswith("L")
            ]
            if any(x.startswith("CJK UNIFIED IDEOGRAPH") for x in letters) and all(
                x.startswith(
                    ("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH", "LATIN")
                )
                for x in letters
            ):
                claim["language"] = "zh"
        if not names or not any(c["kind"] == "primary" for c in names):
            raise ValueError("Missing soruly primary title")
        rows.append(_row("anilist", item.get("id"), names))
    return validate_catalogue(rows)


def fetch_titles(client, url, previous=None, target=None):
    response = client.get(url)
    response.raise_for_status()
    from anime_mapping_db.pipeline.upstream_versions import verify_projected_bytes

    verify_projected_bytes(response.content)
    if len(response.content) > 8 * 1024 * 1024:
        raise ValueError("Soruly dump exceeds size budget")
    return project_soruly_chinese(response.json())
