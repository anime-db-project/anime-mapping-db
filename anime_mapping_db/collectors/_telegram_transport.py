"""Shared read-only Telegram connection, credentials and group validation."""

from __future__ import annotations


import asyncio
import os

from anime_mapping_db.pipeline.collection_failures import CollectionFailure
from contextlib import asynccontextmanager


@asynccontextmanager
async def telegram_group(prefix):
    from telethon import TelegramClient, types
    from telethon.sessions import StringSession, SQLiteSession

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
        yield client, entity, group_id
    finally:
        await client.disconnect()


def run_telegram(coro):
    try:
        return asyncio.run(coro)
    except Exception as exc:
        known = {
            "Telegram collection and redistribution permission required": "permission_not_confirmed",
            "Missing Telegram source credentials": "telegram_credentials_invalid",
            "Telegram session is not authorized": "telegram_session_unauthorized",
            "Configured Telegram group is not accessible": "telegram_group_inaccessible",
            "Protected content group is not collected": "telegram_protected_group",
            "OnWave requires a forum group": "telegram_not_forum",
            "Repeated Telegram forum page": "pagination_invalid",
            "Empty Telegram forum catalogue": "telegram_empty_catalogue",
            "Incomplete Telegram forum catalogue": "pagination_invalid",
        }
        reason = known.get(str(exc), "telegram_error")
        if type(exc).__name__ == "FloodWaitError":
            reason = "rate_limited"
        raise CollectionFailure(reason) from None
