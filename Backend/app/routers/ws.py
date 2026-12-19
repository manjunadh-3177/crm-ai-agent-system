"""WebSocket route for live CRM notifications."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from app.core.auth import resolve_websocket_auth_context
from app.events.ws import manager

logger = logging.getLogger("acufy.ws")
router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Connect a team-scoped live notification socket."""
    try:
        auth = await resolve_websocket_auth_context(websocket)
    except HTTPException:
        await websocket.close(code=4401)
        return
    except Exception:
        logger.exception("Could not authenticate WebSocket")
        await websocket.close(code=1011)
        return

    await manager.connect(auth.team_id, websocket)
    try:
        await websocket.send_json({"type": "connection", "status": "live", "team_id": str(auth.team_id)})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(auth.team_id, websocket)
