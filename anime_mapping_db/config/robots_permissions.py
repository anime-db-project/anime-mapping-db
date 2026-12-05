"""Operator-confirmed permission for fixed, source-specific metadata routes."""

from __future__ import annotations

import hashlib
import os
import re
from urllib.parse import urlsplit

# These patterns describe the already implemented metadata requests, not an
# arbitrary site-wide exemption. New routes require an explicit code review.
_SLUG = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,240}"
_NUM = r"[1-9][0-9]*"
_NUMBERED = r"/(?:[A-Za-z0-9_-]+/)*[1-9][0-9]*-[A-Za-z0-9_-]+\.html"
_SITEMAP = r"/(?:sitemap(?:_index)?|[A-Za-z0-9_-]+-sitemap[0-9]*)\.xml(?:\.gz)?"
_WP_PAGE = r"(?:/page/[1-9][0-9]*)?/?"

# hostname, full path patterns
ROUTES = {
    "titles_anixart": ("anixart-app.com", (rf"/release/{_NUM}/?",)),
    "titles_aniliberty_franchises": (
        "api.anilibria.app",
        (
            r"/api/v1/anime/franchises(?:/[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})?",
        ),
    ),
    "titles_tsukuyomi": ("tsukuyomi.tv", (r"/api/library/media/browse",)),
    "titles_dublyazhnaya": ("dublyajnaya.studio", (r"/projects\.json",)),
    "titles_animeone": (
        "animeone.click",
        (r"/sitemap\.xml", r"/news_pages(?:_?\d+)?\.xml", _NUMBERED),
    ),
    "titles_an1me": ("an1me.to", (r"/wp-json/wp/v2/anime",)),
    "titles_animezone": (
        "animezone.pl",
        (
            r"/sitemap\.xml",
            r"/sitemap-series-\d+\.xml\.gz",
            rf"/(?:pl|en)/series/{_SLUG}/?",
        ),
    ),
    "titles_frixysubs": (
        "frixysubs.pl",
        (r"/FrixySubsAnime-sitemap\.xml\.gz", rf"/anime/{_SLUG}/?"),
    ),
    "titles_animexin": (
        "animexin.dev",
        (r"/sitemap_index\.xml", r"/anime-sitemap\d*\.xml", rf"/(?:anime/)?{_SLUG}/?"),
    ),
    "titles_anoboye": (
        "anoboye.com",
        (r"/sitemap\.xml", r"/anime-sitemap\d*\.xml", rf"/{_SLUG}/?"),
    ),
    "titles_donghuastream": (
        "donghuastream.org",
        (r"/sitemap_index\.xml", r"/anime-sitemap\d*\.xml", rf"/anime/{_SLUG}/?"),
    ),
    "titles_luciferdonghua": (
        "luciferdonghua.in",
        (r"/sitemap_index\.xml", r"/anime-sitemap\d*\.xml", rf"/anime/{_SLUG}/?"),
    ),
    "titles_franime": ("franime.fr", (r"/sitemap_animes\.txt",)),
    "titles_animeav1": ("animeav1.com", (r"/catalogo/?", rf"/media/{_SLUG}/?")),
    "titles_anizone": ("anizone.to", (r"/anime/?", r"/livewire/update")),
    "titles_latanime": ("latanime.org", (r"/animes/?", rf"/anime/{_SLUG}/?")),
    "titles_monoschinos": (
        "monoschinos.st",
        (r"/sitemap\.xml", r"/sitemap-(?:\d{4}-\d{2}|misc)\.xml", rf"/anime/{_SLUG}/?"),
    ),
    "titles_voiranime": (
        "voiranime.cx",
        (r"/liste-danimes" + _WP_PAGE, rf"/anime/{_SLUG}/?"),
    ),
    "titles_animeyard": ("animeyard.org", (r"/news_pages(?:_?\d+)?\.xml", _NUMBERED)),
    # Proxer remains administratively suspended irrespective of permission.
    "titles_proxer": ("proxer.me", (r"/api/v1/list/entrysearch",)),
    "titles_animego": (
        "animego.me",
        (rf"/anime(?:/{_NUM})?/?", rf"/anime/[a-z0-9][a-z0-9-]{{0,240}}-{_NUM}/?"),
    ),
    "titles_onwave": ("onwavedub.org", (r"/api/v1/catalog", rf"/api/v1/anime/{_NUM}")),
    "titles_animevost": (
        "animevost.org",
        (r"/sitemap\.xml", rf"/tip/[a-z0-9-]+/{_NUM}-[a-z0-9-]+\.html"),
    ),
    "titles_bsto": ("bs.to", (r"/andere-serien", rf"/serie/{_SLUG}/?")),
    "tioanime": ("tioanime.com", (r"/directorio/?", rf"/anime/{_SLUG}/?")),
    "aniyan": ("aniyan.net", (_SITEMAP, rf"/a/{_NUM}/{_SLUG}/?")),
    "anidream": ("anidream.cc", (_SITEMAP, rf"/series/{_SLUG}/?")),
    "aninexus": ("aninexus.to", (_SITEMAP, rf"/tv-show/{_SLUG}/?")),
    "animepahe": ("animepahe.com", (_SITEMAP, rf"/anime/{_SLUG}/?")),
    "animeunity": ("animeunity.cx", (r"/api/archive", rf"/anime/{_NUM}-{_SLUG}/?")),
    "animeonsen": ("www.animeonsen.xyz", (_SITEMAP, rf"/details/{_SLUG}/?")),
    "animewho": ("animewho.com", (_SITEMAP, rf"/ceviriler/anime/{_SLUG}/?")),
    "hinatasoul": ("hinatasoul.com", (_SITEMAP, rf"/anime(?:-dublado)?/{_SLUG}/?")),
    "witanime": ("witanime.pics", (_SITEMAP, rf"/anime/{_SLUG}/?")),
    "miruro": ("miruro.to", (_SITEMAP, rf"/info/[A-Za-z0-9_-]{{20,64}}/{_SLUG}/?")),
}
SOURCES = frozenset(ROUTES)


def permission_key(importer: str) -> str:
    return f"MAPPINGS_{importer.removeprefix('titles_').upper()}_ROBOTS_PERMISSION_CONFIRMED"


def approved_paths(importer: str) -> tuple[str, ...]:
    if importer not in ROUTES or os.environ.get(permission_key(importer)) != "1":
        return ()
    if importer.startswith("titles_"):
        key = f"MAPPINGS_{importer.removeprefix('titles_').upper()}_TITLES_PERMISSION_CONFIRMED"
        if os.environ.get(key) != "1":
            return ()
    return ROUTES[importer][1]


def permission_fingerprint(importer: str) -> str | None:
    paths = approved_paths(importer)
    if not paths:
        return None
    return hashlib.sha256(repr((ROUTES[importer][0], paths)).encode()).hexdigest()


def permits_metadata_url(importer: str, origin: str, url: str) -> bool:
    paths = approved_paths(importer)
    if not paths:
        return False
    base, target = urlsplit(origin), urlsplit(url)
    if (
        target.scheme != "https"
        or base.scheme != "https"
        or target.netloc != base.netloc
        or target.netloc != ROUTES[importer][0]
        or target.fragment
        or target.username
        or target.password
        or "%" in target.path
        or "\\" in target.path
        or "//" in target.path
        or any(p in {".", ".."} for p in target.path.split("/"))
    ):
        return False
    # Root-slug collectors must never treat administrative paths as titles.
    if target.path.strip("/").lower() in {
        "admin",
        "login",
        "logout",
        "register",
        "account",
        "profile",
        "search",
        "player",
        "watch",
        "wp-admin",
        "wp-login",
        "api",
        "settings",
        "user",
        "users",
        "download",
        "stream",
        "private",
    }:
        return False
    # Retain exact known query parameters for the special browse API.
    if (
        importer == "titles_tsukuyomi"
        and target.query
        and not re.fullmatch(
            r"page=[1-9][0-9]*&perPage=(?:25|50)&sort=title", target.query
        )
    ):
        return False
    return any(re.fullmatch(pattern, target.path) for pattern in paths)
