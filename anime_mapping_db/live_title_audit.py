"""Bounded live metadata probes. No snapshots, credentials or title text are printed."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

from anime_mapping_db.config import SOURCE_SPECS, source_preflight
from anime_mapping_db.crawler_policy import user_agent
from anime_mapping_db.malsync_native import fetch_animelib, fetch_docchi
from anime_mapping_db.title_catalogues import (
    fetch_api,
    project_anisearch,
    project_wikidata,
)
from anime_mapping_db.yummyani import fetch_catalog


def run() -> dict:
    report = {}
    selected = {
        "docchi",
        "animelib",
        "yummyani",
        "titles_mal",
        "titles_shikimori",
        "titles_anilist",
        "titles_kitsu",
        "titles_anidb",
        "titles_imdb",
        "titles_anisearch",
        "titles_wikidata",
    }
    for spec in SOURCE_SPECS:
        key = spec.importer
        if key not in selected:
            continue
        reason = source_preflight(spec)
        if reason:
            report[key] = {"status": "skipped", "reason": reason}
            continue
        headers = {"User-Agent": user_agent(), "Accept": "application/json"}
        if key == "titles_mal":
            headers["X-MAL-CLIENT-ID"] = os.environ["MAPPINGS_MAL_CLIENT_ID"]
        if key == "yummyani":
            headers["X-Application"] = os.environ["MAPPINGS_YUMMYANI_APPLICATION_TOKEN"]
        if key == "titles_kitsu":
            headers["Accept"] = "application/vnd.api+json"
        if key == "animelib":
            headers.update({"Site-Id": "5", "Referer": "https://v5.animelib.org/"})
        try:
            with httpx.Client(
                timeout=25, follow_redirects=False, headers=headers
            ) as client:
                if key in ("titles_anidb", "titles_imdb"):
                    response = client.head(spec.url)
                    report[key] = {
                        "status": "head_only",
                        "http": response.status_code,
                    }
                    continue
                if key == "docchi":
                    rows = fetch_docchi(client, spec.url)
                elif key == "animelib":
                    rows = fetch_animelib(client, spec.url, max_pages=1)
                elif key == "yummyani":
                    rows = fetch_catalog(client, spec.url, max_pages=1)
                elif key == "titles_wikidata":
                    response = client.get(
                        spec.url,
                        params={
                            "action": "wbgetentities",
                            "format": "json",
                            "ids": "Q101244908",
                            "props": "info|labels|aliases",
                            "maxlag": 5,
                        },
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if "error" in payload:
                        report[key] = {
                            "status": "api_error",
                            "code": str(payload["error"].get("code", "unknown"))[:80],
                        }
                        continue
                    rows = [project_wikidata(payload["entities"]["Q101244908"])]
                elif key == "titles_anisearch":
                    # Known Cowboy Bebop ID, not an arbitrary range probe.
                    response = client.get(spec.url + "/1572/full")
                    response.raise_for_status()
                    rows = [
                        project_anisearch(item)
                        for item in response.json()["results"]
                        if str(item.get("id")) == "1572"
                    ]
                    if not rows:
                        raise ValueError("AniSearch sample identity mismatch")
                else:
                    rows = fetch_api(client, key, max_pages=1)
                names = [name for row in rows for name in row.get("title_names", [])]
                report[key] = {
                    "status": "sample_ok",
                    "sample_ids": len(rows),
                    "sample_names": len(names),
                    "fields": sorted({name["field"] for name in names}),
                    "languages": sorted({name["language"] for name in names}),
                }
        except httpx.HTTPStatusError as exc:
            report[key] = {"status": "http_error", "http": exc.response.status_code}
        except Exception as exc:
            report[key] = {"status": "failed", "error_type": type(exc).__name__}
    return report


if __name__ == "__main__":
    output = json.dumps(run(), ensure_ascii=False, indent=2, sort_keys=True)
    Path("live-title-audit.json").write_text(output, encoding="utf-8")
    print(output)
