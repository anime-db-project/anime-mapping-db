"""Dublyazhnaya Telegram filename title metadata and message IDs."""

from __future__ import annotations


import hashlib
import re
import unicodedata
from anime_mapping_db.title_names import clean_name, project_names
from anime_mapping_db.collectors._telegram_transport import telegram_group, run_telegram

DUB_FILE = re.compile(r"(?i)^\s*\[DUB\]\s*(.+?)\.mkv$")
EPISODE = re.compile(
    r"(?i)^(.*?)\s*(?:[-–—_. ]+\s*)?(?:S(\d{1,2})E(\d{1,4})|(?:EP(?:ISODE)?|СЕРИЯ)[ ._-]*(\d{1,4})|(\d{1,4})[ ._-]*(?:СЕРИЯ|EPISODE)|[-–—]\s*(\d{1,4}))\s*(?:\[[^\]]+\]\s*)*$"
)


# Scope: this is a filename-derived grouping key, not an asserted native title ID.
def flat_file_record(group_id, message_id, filename):
    m = DUB_FILE.fullmatch(filename or "")
    if not m:
        return None
    match = EPISODE.fullmatch(m[1].strip())
    if not match:
        return None
    name = clean_name(match[1].strip(" -_.–—"))
    if not name or len(name) > 250:
        return None
    season = int(match[2]) if match[2] else None
    episode = int(next(v for v in match.groups()[2:] if v is not None))
    if episode < 1:
        return None
    normalized = " ".join(unicodedata.normalize("NFKC", name).casefold().split())
    key = hashlib.sha256(f"{group_id}:{normalized}:{season or 0}".encode()).hexdigest()[
        :32
    ]
    row = {
        "id": f"{group_id}:{key}",
        "title_names": project_names(
            {"filename_title": name}, (("filename_title", "und", "primary"),)
        ),
        "external_references": {
            "dublyazhnaya_telegram_message": [f"{group_id}:{message_id}"]
        },
        "last_message_id": message_id,
    }
    from anime_mapping_db.work_catalogue import related

    related(
        row,
        "dublyazhnaya_telegram_message",
        f"{group_id}:{message_id}",
        "has_message",
        "filename.episode",
        position=f"S{season}E{episode}" if season is not None else str(episode),
    )
    return row


def merge_flat(previous, fresh):
    rows = {r["id"]: r for r in previous or []}
    for r in fresh:
        old = rows.get(r["id"])
        if old is None:
            rows[r["id"]] = r
            continue
        old["last_message_id"] = max(
            old.get("last_message_id", 0), r["last_message_id"]
        )
        key = "dublyazhnaya_telegram_message"
        refs = old.setdefault("external_references", {}).setdefault(key, [])
        refs[:] = sorted(set(refs + r["external_references"][key]))
        claims = old.setdefault("work_relations", [])
        for claim in r.get("work_relations", []):
            if claim not in claims:
                claims.append(claim)
    return list(rows.values())


async def fetch_group(previous):
    from telethon import types

    async with telegram_group("MAPPINGS_DUBLYAZHNAYA_TELEGRAM") as (
        client,
        entity,
        group_id,
    ):
        if getattr(entity, "forum", False):
            raise ValueError("Dubbing group must not be a forum")
        # Process oldest-to-newest chunks, retaining the checkpoint only in
        # the projected snapshot. No arbitrary text messages or media reads.
        previous = previous or []
        if any(not str(r.get("id", "")).startswith(f"{group_id}:") for r in previous):
            raise ValueError("Previous snapshot belongs to another group")
        checkpoint = max((r.get("last_message_id", 0) for r in previous), default=0)
        fresh = []
        high_water = checkpoint
        async for message in client.iter_messages(
            entity,
            min_id=checkpoint,
            reverse=True,
            limit=1000,
            filter=types.InputMessagesFilterDocument,
        ):
            high_water = max(high_water, message.id)
            doc = message.document
            if doc is None:
                continue
            filename = next(
                (
                    a.file_name
                    for a in doc.attributes
                    if isinstance(a, types.DocumentAttributeFilename)
                ),
                "",
            )
            row = flat_file_record(group_id, message.id, filename)
            if row:
                fresh.append(row)
        rows = merge_flat(previous, fresh)
        if not rows:
            raise ValueError("No recognized DUB filename metadata")
        rows[0]["last_message_id"] = max(rows[0].get("last_message_id", 0), high_water)
        return rows


def fetch_titles(client, url, previous=None, target=None):
    return run_telegram(fetch_group(previous))


def format_title_url(provider, template, value):
    if provider != "dublyazhnaya_telegram_message" or template != "https://t.me/c/{id}":
        return None
    if not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", value):
        return None
    group, message = value.split(":")
    if not (True):
        return None
    return f"https://t.me/c/{group}/{message}"
