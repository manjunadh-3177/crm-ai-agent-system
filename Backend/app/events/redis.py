"""Shared Redis client and event publishing."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis, from_url

from app.core.config import get_settings

logger = logging.getLogger("acufy.events.redis")
EVENT_CHANNEL = "acufy:events"
# Identifies this process. A PID is not enough: every container's main process is PID 1.
EVENT_SOURCE_ID = uuid4().hex

_client: Redis | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


def create_redis_client(**kwargs: Any) -> Redis | None:
    """Create a dedicated client, or return None when Redis is not configured."""
    settings = get_settings()
    if not settings.redis_url:
        return None
    return from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2, **kwargs)


def get_redis_client() -> Redis | None:
    """Return the client shared by this event loop. Callers must not close it."""
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    if _client is None or _client_loop is not loop:
        _client = create_redis_client(socket_timeout=5)
        _client_loop = loop
    return _client


async def close_redis_client() -> None:
    """Close the shared client on shutdown."""
    global _client, _client_loop
    if _client is not None:
        await _client.aclose()
    _client = None
    _client_loop = None


async def publish_event(name: str, payload: dict[str, Any]) -> bool:
    """Publish an event to the other processes. Returns False when Redis is unavailable."""
    client = get_redis_client()
    if client is None:
        return False

    envelope = {
        "name": name,
        "payload": payload,
        "emitted_at": datetime.now(UTC).isoformat(),
        "source_id": EVENT_SOURCE_ID,
    }
    try:
        await client.publish(EVENT_CHANNEL, json.dumps(envelope, default=str))
    except Exception as exc:
        logger.warning("Could not publish event %s: %s", name, exc)
        return False
    return True


async def check_redis_connection() -> bool:
    """Return whether Redis is reachable."""
    client = get_redis_client()
    if client is None:
        return False
    try:
        return bool(await client.ping())
    except Exception:
        return False
