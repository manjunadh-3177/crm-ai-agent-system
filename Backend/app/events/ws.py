"""Team-scoped WebSocket notification manager."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import defaultdict
from typing import Any
from uuid import UUID

from fastapi import WebSocket

from app.events.redis import EVENT_CHANNEL, EVENT_SOURCE_ID, create_redis_client

logger = logging.getLogger("acufy.events.ws")

WS_EVENT_NAMES = {
    "approval.created",
    "approval.updated",
    "agent_run.completed",
    "deal.stage_changed",
    "sms.received",
    "sms.updated",
    "meeting.created",
    "meeting.updated",
    "meeting.completed",
    "meeting.cancelled",
    "meeting.deleted",
    "team.members_changed",
}


class ConnectionManager:
    """Track active team-scoped WebSocket connections."""

    def __init__(self) -> None:
        self._connections: defaultdict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, team_id: UUID, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections[str(team_id)].add(websocket)

    def disconnect(self, team_id: UUID | str, websocket: WebSocket) -> None:
        sockets = self._connections.get(str(team_id))
        if sockets is None:
            return
        sockets.discard(websocket)
        if not sockets:
            self._connections.pop(str(team_id), None)

    async def broadcast(self, team_id: UUID | str, message: dict[str, Any]) -> None:
        team_key = str(team_id)
        stale: list[WebSocket] = []
        for websocket in tuple(self._connections.get(team_key, ())):
            try:
                await websocket.send_json(message)
            except Exception:
                stale.append(websocket)

        for websocket in stale:
            self.disconnect(team_key, websocket)

    async def close_team(self, team_id: UUID | str) -> None:
        """Close a team's connections. Browsers reconnect, which checks access again."""
        for websocket in tuple(self._connections.pop(str(team_id), ())):
            with contextlib.suppress(Exception):
                await websocket.close(code=1012)


manager = ConnectionManager()
_redis_listener_task: asyncio.Task[None] | None = None


async def broadcast_ws_event(name: str, payload: dict[str, Any]) -> None:
    """Broadcast a supported event to the relevant team room."""
    if name not in WS_EVENT_NAMES:
        return

    team_id = payload.get("team_id")
    if not team_id:
        return
    if name == "team.members_changed":
        await manager.close_team(str(team_id))
        return

    await manager.broadcast(
        str(team_id),
        {
            "type": "event",
            "name": name,
            "payload": payload,
        },
    )


async def start_redis_ws_bridge() -> None:
    """Subscribe to Redis events so worker-generated updates reach WebSocket clients."""
    global _redis_listener_task
    if _redis_listener_task is None or _redis_listener_task.done():
        _redis_listener_task = asyncio.create_task(_redis_ws_bridge_loop())


async def stop_redis_ws_bridge() -> None:
    """Stop the background Redis listener."""
    global _redis_listener_task
    if _redis_listener_task is not None:
        _redis_listener_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _redis_listener_task
        _redis_listener_task = None


async def _redis_ws_bridge_loop() -> None:
    while True:
        client = create_redis_client()
        if client is None:
            return

        try:
            pubsub = client.pubsub()
            await pubsub.subscribe(EVENT_CHANNEL)
            logger.info("WebSocket bridge subscribed to Redis channel %s", EVENT_CHANNEL)

            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue

                raw_data = message.get("data")
                if not isinstance(raw_data, str):
                    continue

                event = json.loads(raw_data)
                if event.get("source_id") == EVENT_SOURCE_ID:
                    continue
                await broadcast_ws_event(
                    str(event.get("name")),
                    dict(event.get("payload") or {}),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("WebSocket bridge lost its Redis subscription; retrying in 5 seconds.", exc_info=True)
            await asyncio.sleep(5)
        finally:
            await client.aclose()

