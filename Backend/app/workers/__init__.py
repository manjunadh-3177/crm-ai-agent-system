"""arq worker. Start it with ``arq app.workers.WorkerSettings``."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from arq import cron

from app.ai.llm import flush_traces
from app.core.config import get_settings
from app.core.db import engine
from app.events.redis import close_redis_client
from app.jobs import (
    JOB_FUNCTIONS,
    QUEUE_NAME,
    close_job_resources,
    daily_sweep,
    recover_interrupted_work,
    redis_settings,
)


async def _startup(_ctx: dict[str, Any]) -> None:
    logging.basicConfig(
        level=get_settings().log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


async def _shutdown(_ctx: dict[str, Any]) -> None:
    await close_job_resources()
    await close_redis_client()
    await asyncio.to_thread(flush_traces)
    await engine.dispose()


class WorkerSettings:
    """arq worker configuration."""

    functions = list(JOB_FUNCTIONS.values())
    cron_jobs = [
        cron(daily_sweep, hour=6, minute=0, timeout=3600),  # type: ignore[arg-type]
        cron(recover_interrupted_work, minute=set(range(0, 60, 5))),  # type: ignore[arg-type]
    ]
    redis_settings = redis_settings()
    queue_name = QUEUE_NAME
    on_startup = _startup
    on_shutdown = _shutdown
    max_jobs = 10
    job_timeout = 300
    # A job that died mid-send must not be replayed automatically.
    max_tries = 1
    keep_result = 3600
    # dispatch_job treats a missing heartbeat as "no worker", so refresh it often.
    health_check_interval = 15


__all__ = ["WorkerSettings"]
