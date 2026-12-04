"""Read-only, explicitly authorized Telegram catalogue metadata.

No media, chat history dumps, invitations, user/sender details or private
session material are included in output. The private source is opt-in.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import unicodedata

from anime_mapping_db.title_names import clean_name, project_names

TELEGRAM_IMPORTERS = frozenset(
    {"titles_onwave_telegram", "titles_dublyazhnaya_telegram"}
)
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
    return {
        "id": f"{group_id}:{key}",
        "title_names": project_names(
            {"filename_title": name}, (("filename_title", "und", "primary"),)
        ),
        "external_references": {
            "dublyazhnaya_telegram_message": [f"{group_id}:{message_id}"]
        },
        "last_message_id": message_id,
    }


def topic_record(group_id, topic_id, title):
    # General and deleted topics are not title identifiers.
    name = clean_name(title)
    if topic_id <= 1 or not name:
        return None
    return {
        "id": f"{group_id}:{topic_id}",
        "title_names": project_names(
            {"topic_title": name}, (("topic_title", "und", "primary"),)
        ),
    }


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
    return list(rows.values())


async def _fetch(importer, previous):
    from telethon import TelegramClient, functions, types
    from telethon.sessions import StringSession, SQLiteSession

    prefix = (
        "MAPPINGS_ONWAVE_TELEGRAM"
        if importer == "titles_onwave_telegram"
        else "MAPPINGS_DUBLYAZHNAYA_TELEGRAM"
    )
    if os.environ.get(prefix + "_TITLES_PERMISSION_CONFIRMED") != "1":
        raise ValueError("Telegram collection and redistribution permission required")
    # Each secret is independently optional until this source is enabled.
    api_id = os.environ.get("MAPPINGS_TELEGRAM_API_ID", "")
    api_hash = os.environ.get("MAPPINGS_TELEGRAM_API_HASH", "")
    session_value = os.environ.get("MAPPINGS_TELEGRAM_SESSION", "")
    group = os.environ.get(prefix + "_GROUP_ID", "")
    if (
        not api_id.isdecimal()
        or not api_hash
        or not session_value
        or not group.isdecimal()
    ):
        raise ValueError("Missing Telegram source credentials")
    group_id = int(group)
    # Local-only SQLite session support: no session file is copied or inspected.
    # Hosted CI should use a separately authorized StringSession secret.
    if os.environ.get("MAPPINGS_TELEGRAM_LOCAL_SESSION_FILE") == "1":
        session = SQLiteSession(session_value)
        session.save_entities = False
    else:
        session = StringSession(session_value)
    client = TelegramClient(
        session,
        int(api_id),
        api_hash,
        receive_updates=False,
        request_retries=0,
        connection_retries=1,
        flood_sleep_threshold=0,
    )
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise ValueError("Telegram session is not authorized")
        entity = None
        async for dialog in client.iter_dialogs():
            if getattr(dialog.entity, "id", None) == group_id:
                entity = dialog.entity
                break
        if not isinstance(entity, types.Channel):
            raise ValueError("Configured Telegram group is not accessible")
        if getattr(entity, "noforwards", False):
            raise ValueError("Protected content group is not collected")
        if importer == "titles_onwave_telegram":
            if not getattr(entity, "forum", False):
                raise ValueError("OnWave requires a forum group")
            rows = {}
            seen = set()
            offset_date = None
            offset_id = offset_topic = 0
            for _ in range(50):
                payload = await client(
                    functions.messages.GetForumTopicsRequest(
                        peer=entity,
                        offset_date=offset_date,
                        offset_id=offset_id,
                        offset_topic=offset_topic,
                        limit=100,
                    )
                )
                topics = [t for t in payload.topics if isinstance(t, types.ForumTopic)]
                if not topics:
                    break
                for t in topics:
                    if t.id in seen:
                        continue
                    seen.add(t.id)
                    row = topic_record(group_id, t.id, t.title)
                    if row:
                        rows[row["id"]] = row
                if len(seen) >= payload.count or len(topics) < 100:
                    break
                last = topics[-1]
                next_offset = (last.top_message, last.id)
                if next_offset == (offset_id, offset_topic):
                    raise ValueError("Repeated Telegram forum page")
                offset_id, offset_topic = next_offset
                offset_date = next(
                    (m.date for m in payload.messages if m.id == offset_id), last.date
                )
            if not rows:
                raise ValueError("Empty Telegram forum catalogue")
            # Refuse truncated large forum snapshots.
            if len(seen) < payload.count - 1:
                raise ValueError("Incomplete Telegram forum catalogue")
            return list(rows.values())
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
    finally:
        await client.disconnect()


def fetch_telegram(importer, previous=None):
    if importer not in TELEGRAM_IMPORTERS:
        raise ValueError("Unsupported Telegram importer")
    try:
        return asyncio.run(_fetch(importer, previous))
    except Exception as exc:
        # Never include session strings or arbitrary RPC payloads in logs.
        raise RuntimeError(
            f"Telegram metadata collection stopped: {type(exc).__name__}"
        ) from None
