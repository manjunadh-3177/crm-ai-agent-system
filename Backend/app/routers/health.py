"""Health check endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.ai.llm import get_ai_health
from app.core.db import engine
from app.events import check_redis_connection

router = APIRouter(tags=["health"], prefix="/health")


async def _database_is_reachable() -> bool:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        return False
    return True


@router.get("")
async def health_check() -> dict[str, str]:
    """Liveness: the process is up. Does not touch any dependency."""
    return {"status": "ok"}


@router.get("/ready")
async def readiness_check(response: Response) -> dict[str, Any]:
    """Readiness: the database is required; Redis is optional because jobs can run in-process."""
    database = await _database_is_reachable()
    redis = await check_redis_connection()
    if not database:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if database else "error",
        "database": "connected" if database else "unavailable",
        "redis": "connected" if redis else "unavailable",
    }


@router.get("/ai")
async def ai_health() -> dict[str, str]:
    """Return configured AI provider information."""
    return get_ai_health()
