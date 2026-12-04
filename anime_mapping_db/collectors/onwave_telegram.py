"""OnWave Telegram forum title metadata."""

from __future__ import annotations

import re


from anime_mapping_db.title_names import clean_name, project_names
from anime_mapping_db.collectors._telegram_transport import telegram_group, run_telegram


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


async def fetch_group():
    from telethon import functions, types

    async with telegram_group("MAPPINGS_ONWAVE_TELEGRAM") as (client, entity, group_id):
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


def fetch_titles(client, url, previous=None, target=None):
    return run_telegram(fetch_group())


def format_title_url(provider, template, value):
    if provider != "onwave_telegram_topic" or template != "https://t.me/c/{id}":
        return None
    if not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", value):
        return None
    group, message = value.split(":")
    if not (int(message) > 1):
        return None
    return f"https://t.me/c/{group}/{message}"
