"""Application event bus."""

from app.events.bus import emit_event, register_handler
from app.events.redis import check_redis_connection
from app.events.ws import WS_EVENT_NAMES, broadcast_ws_event

for _event_name in WS_EVENT_NAMES:
    register_handler(_event_name, broadcast_ws_event)

__all__ = ["check_redis_connection", "emit_event", "register_handler"]
