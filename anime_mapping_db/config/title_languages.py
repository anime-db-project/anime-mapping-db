from __future__ import annotations

import re

# Versioned independently of the physical SQLite storage format.
TITLE_LANGUAGE_PROFILE = "base-language-evidence-v2"

LANGUAGE_TAG = re.compile(
    r"[a-z]{2,8}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2}|-[0-9]{3})?(?:-[a-z0-9]{4,8})*(?:-[a-z0-9](?:-[a-z0-9]{2,8})+)*"
)

# Provider-specific historical labels, not general BCP 47 aliases.
_ANIDB = {
    "al": "sq",
    "bd": "bn",
    "bur": "my",
    "es-ca": "ca",
    "es-ga": "gl",
    "es-pv": "eu",
}
_KITSU = {
    "jp-jp": "ja",
    "kr-ko": "und",
    "xh-cn": "und",
    # These fields mix English titles and transliterations of other languages.
    # The original Kitsu key is retained in source_field; do not guess.
    "en-ar": "und",
    "en-ch": "und",
    "en-cn": "und",
    "en-il": "und",
    "en-kr": "und",
    "en-th": "und",
}
_NON_LANGUAGE = {"short", "short-ja", "other", "qbn", "qbo"}
_LANGUAGE_ALIASES = {"iw": "he", "in": "id", "ji": "yi", "bur": "my", "scc": "sr"}
# A single base language groups regional translations; retain distinct scripts.


def canonical_language(value: object, *, importer: str = "") -> str:
    """Canonical catalogue label; do not infer language from a title's spelling."""
    if not isinstance(value, str):
        return "und"
    raw = value.strip().replace("_", "-")
    lower = raw.lower()
    if not lower or lower in _NON_LANGUAGE:
        return "und"
    if lower in ("romaji", "en-jp"):
        return "ja-Latn"
    if importer == "titles_anidb" and lower in _ANIDB:
        return _ANIDB[lower]
    if importer == "titles_kitsu" and lower in _KITSU:
        return _KITSU[lower]
    transliteration = re.fullmatch(r"x-([a-z]{2,3})t", lower)
    if transliteration:
        return _LANGUAGE_ALIASES.get(transliteration[1], transliteration[1]) + "-Latn"
    parts = raw.split("-")
    tag = "-".join(
        [parts[0].lower()]
        + [
            p.title()
            if len(p) == 4 and p.isalpha()
            else p.upper()
            if (len(p) == 2 and p.isalpha()) or (len(p) == 3 and p.isdigit())
            else p.lower()
            for p in parts[1:]
        ]
    )
    if not LANGUAGE_TAG.fullmatch(tag):
        return "und"
    base = _LANGUAGE_ALIASES.get(parts[0].lower(), parts[0].lower())
    if base in {"al", "bd", "jp"}:
        return "und"
    if base == "und":
        return "und"
    script = next((p.title() for p in parts[1:2] if len(p) == 4 and p.isalpha()), None)
    if script:
        return base + "-" + script
    return base
