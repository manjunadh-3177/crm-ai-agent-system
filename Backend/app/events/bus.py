"""In-process event bus with Redis fan-out."""

from __future__ import annotations

import inspect
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from app.events.redis import publish_event

logger = logging.getLogger("acufy.events")

EventHandler = Callable[[str, dict[str, Any]], Any | Awaitable[Any]]

_handlers: defaultdict[str, list[EventHandler]] = defaultdict(list)


def register_handler(name: str, handler: EventHandler) -> None:
    """Register a handler for an event name."""
    if handler not in _handlers[name]:
        _handlers[name].append(handler)


async def emit_event(name: str, payload: dict[str, Any]) -> None:
    """Notify local handlers and other processes.

    Events are emitted after the database commit, so a failing handler is logged
    rather than turned into an error for a request that already succeeded.
    """
    logger.debug("event %s %s", name, payload)
    for handler in _handlers.get(name, []):
        try:
            result = handler(name, payload)
            if inspect.isawaitable(result):
                await result
        except Exception:
            logger.exception("Handler failed for event %s", name)

    await publish_event(name, payload)
