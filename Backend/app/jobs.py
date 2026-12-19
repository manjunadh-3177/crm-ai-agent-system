"""Background jobs.

``dispatch_job`` sends work to the arq worker, or runs it inside this process when no
worker is online. Exactly one of the two happens, so a job is never executed twice.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.jobs import Job

from app.core.config import get_settings
from app.core.db import tenant_session
from app.events.redis import get_redis_client

logger = logging.getLogger("acufy.jobs")

QUEUE_NAME = "arq:queue"
HEALTH_CHECK_KEY = f"{QUEUE_NAME}:health-check"
IMPORT_QUEUE_THRESHOLD_BYTES = 128_000

JobFunction = Callable[..., Awaitable[dict[str, Any]]]


# --- Job functions ------------------------------------------------------------
# Every job takes keyword arguments and a team_id string, which also scopes the job
# list in the UI. Exceptions propagate so that arq records the job as failed.


async def deliver_approval_job(_ctx: dict[str, Any], *, team_id: str, approval_id: str) -> dict[str, Any]:
    """Send an approved message."""
    from app.services.delivery import deliver_approval

    async with tenant_session(UUID(team_id)) as db:
        return await deliver_approval(db, approval_id=UUID(approval_id), team_id=UUID(team_id))


async def workflow_job(
    _ctx: dict[str, Any],
    *,
    team_id: str,
    workflow: str,
    trigger: str,
    entity_id: str | None = None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Run an agent workflow."""
    from app.ai.workflows import run_workflow

    async with tenant_session(UUID(team_id), actor_id) as db:
        outcome = await run_workflow(
            db,
            workflow,
            team_id=UUID(team_id),
            entity_id=UUID(entity_id) if entity_id else None,
            trigger=trigger,
            actor_id=actor_id,
        )
    if outcome["status"] == "failed":
        raise RuntimeError(outcome["result"])
    return outcome


async def csv_import_job(
    _ctx: dict[str, Any],
    *,
    team_id: str,
    entity: str,
    content_b64: str,
    actor_id: str | None = None,
    column_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Import a CSV file that was too large to process inside the request."""
    from app.services.import_export import run_import
    from app.services.notifications import create_notification

    async with tenant_session(UUID(team_id), actor_id) as db:
        try:
            result = await run_import(
                db,
                entity=entity,
                content=base64.b64decode(content_b64),
                team_id=UUID(team_id),
                actor_id=actor_id,
                column_map=column_map,
            )
        except Exception:
            logger.exception("Import of %s failed", entity)
            await db.rollback()
            status, title = "failed", "Import failed"
            message = f"No {entity} were imported. Please try again."
        else:
            status, title = "completed", "Import finished"
            message = f"{result.created} {entity} created, {result.skipped} skipped, {result.failed} failed."
        await create_notification(
            db, team_id=UUID(team_id), user_id=actor_id, type=f"import.{status}", title=title, message=message
        )
        await db.commit()
        return {"status": status, "message": message}


async def daily_sweep(_ctx: dict[str, Any]) -> dict[str, Any]:
    """Scheduled: review every team's pipeline and flag overdue tasks."""
    from app.services.sweeps import run_daily_sweep

    return await run_daily_sweep()


async def recover_interrupted_work(_ctx: dict[str, Any]) -> dict[str, Any]:
    """Scheduled: close deliveries and agent runs that were interrupted."""
    from app.services.agent_runs import fail_interrupted_runs
    from app.services.delivery import fail_stuck_deliveries

    return {
        "status": "completed",
        "deliveries": await fail_stuck_deliveries(),
        "runs": await fail_interrupted_runs(),
    }


JOB_FUNCTIONS: dict[str, JobFunction] = {
    job.__name__: job for job in (deliver_approval_job, workflow_job, csv_import_job)
}


# --- Dispatch -----------------------------------------------------------------

_pool: ArqRedis | None = None
_pool_loop: asyncio.AbstractEventLoop | None = None
_inline_tasks: set[asyncio.Task[None]] = set()


def redis_settings() -> RedisSettings:
    """Connection settings for the arq worker."""
    return RedisSettings.from_dsn(get_settings().redis_url or "redis://localhost:6379/0")


async def _get_pool() -> ArqRedis | None:
    """Return the shared arq pool, or None when Redis is unavailable."""
    global _pool, _pool_loop
    if not get_settings().redis_url:
        return None
    loop = asyncio.get_running_loop()
    if _pool is not None and _pool_loop is loop:
        return _pool
    connection = redis_settings()
    connection.conn_timeout = 2
    connection.conn_retries = 0
    try:
        _pool = await create_pool(connection, default_queue_name=QUEUE_NAME)
    except Exception as exc:
        logger.warning("Job queue unavailable: %s", exc)
        return None
    _pool_loop = loop
    return _pool


async def dispatch_job(function_name: str, **kwargs: Any) -> dict[str, Any]:
    """Run a job in the background. Call this only after committing the data it reads."""
    function = JOB_FUNCTIONS[function_name]
    job_id = uuid4().hex

    if (await get_worker_health())["workers"] == "online" and (pool := await _get_pool()) is not None:
        try:
            await pool.enqueue_job(function_name, _job_id=job_id, **kwargs)
            return {"job_id": job_id, "mode": "worker"}
        except Exception as exc:
            logger.warning("Could not confirm job %s was queued: %s", function_name, exc)
            if await _was_queued(pool, job_id):
                return {"job_id": job_id, "mode": "worker"}

    task = asyncio.create_task(_run_inline(function, function_name, kwargs))
    _inline_tasks.add(task)
    task.add_done_callback(_inline_tasks.discard)
    return {"job_id": job_id, "mode": "inline"}


async def _was_queued(pool: ArqRedis, job_id: str) -> bool:
    """Resolve an ambiguous enqueue error. If Redis cannot say, assume it was queued.

    A lost job can be retried by a person; a customer cannot be un-sent a second email.
    """
    try:
        return (await Job(job_id, pool).info()) is not None
    except Exception:
        return True


async def _run_inline(function: JobFunction, name: str, kwargs: dict[str, Any]) -> None:
    try:
        await function({}, **kwargs)
    except Exception:
        logger.exception("Background job %s failed", name)


async def close_job_resources() -> None:
    """Let in-process jobs finish, then close the queue connection."""
    global _pool
    if _inline_tasks:
        await asyncio.wait(_inline_tasks, timeout=20)
    if _pool is not None:
        await _pool.aclose()
        _pool = None


# --- Monitoring ---------------------------------------------------------------


async def get_worker_health() -> dict[str, Any]:
    """Return Redis and worker health from the worker's heartbeat."""
    offline = {"redis": "unavailable", "workers": "offline", "running_count": 0, "worker_heartbeat": None}
    client = get_redis_client()
    if client is None:
        return offline
    try:
        heartbeat = await client.get(HEALTH_CHECK_KEY)
    except Exception as exc:
        logger.debug("Could not read the worker heartbeat: %s", exc)
        return offline
    if not heartbeat:
        return {**offline, "redis": "connected"}
    running = re.search(r"j_ongoing=(\d+)", heartbeat)
    return {
        "redis": "connected",
        "workers": "online",
        "running_count": int(running.group(1)) if running else 0,
        "worker_heartbeat": heartbeat,
    }


async def list_team_jobs(team_id: UUID, *, limit: int = 20) -> dict[str, Any]:
    """Return the team's queued and recently finished jobs."""
    queued: list[dict[str, Any]] = []
    finished: list[dict[str, Any]] = []
    health = await get_worker_health()
    pool = await _get_pool() if health["redis"] == "connected" else None
    if pool is not None:
        try:
            queued = [
                _serialize_job(job, "queued") for job in await pool.queued_jobs() if _belongs_to_team(job, team_id)
            ]
            finished = [
                _serialize_job(job, "completed" if job.success else "failed")
                for job in await pool.all_job_results()
                if _belongs_to_team(job, team_id)
            ]
        except Exception as exc:
            logger.warning("Could not read the job queue: %s", exc)
    finished.sort(key=lambda item: item["finish_time"], reverse=True)
    return {
        "health": health,
        "counts": {
            "queued": len(queued),
            "completed": sum(item["status"] == "completed" for item in finished),
            "failed": sum(item["status"] == "failed" for item in finished),
        },
        "queued_jobs": queued[:limit],
        "completed_jobs": finished[:limit],
    }


def _belongs_to_team(job: Any, team_id: UUID) -> bool:
    return (job.kwargs or {}).get("team_id") == str(team_id)


def _serialize_job(job: Any, status: str) -> dict[str, Any]:
    result = getattr(job, "result", None)
    summary = (result.get("result") or result.get("status")) if isinstance(result, dict) else None
    return {
        "job_id": getattr(job, "job_id", None),
        "function": (job.kwargs or {}).get("workflow") or job.function,
        "status": status,
        "enqueue_time": job.enqueue_time,
        "finish_time": getattr(job, "finish_time", None),
        "result": "The job failed. See the server logs." if status == "failed" else summary,
    }
