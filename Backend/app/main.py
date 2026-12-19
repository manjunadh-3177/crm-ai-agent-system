"""Acufy CRM FastAPI application entry point."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError

from app.ai.llm import LLMError, flush_traces
from app.core.auth import auth_context_middleware
from app.core.config import get_settings
from app.core.db import engine
from app.events.redis import close_redis_client
from app.events.ws import start_redis_ws_bridge, stop_redis_ws_bridge
from app.jobs import close_job_resources
from app.routers.api import router as api_router
from app.routers.health import router as health_router
from app.routers.unsubscribe import router as unsubscribe_router
from app.routers.ws import router as ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Start the realtime bridge and release shared connections on shutdown."""
    await start_redis_ws_bridge()
    yield
    await stop_redis_ws_bridge()
    await close_job_resources()
    await close_redis_client()
    await asyncio.to_thread(flush_traces)
    await engine.dispose()


async def _llm_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


async def _validation_error_handler(_request: Request, exc: Exception) -> Response:
    """Say which fields are wrong without repeating the input, which may not be valid text."""
    assert isinstance(exc, RequestValidationError)
    problems = [{"type": item["type"], "loc": item["loc"], "msg": item["msg"]} for item in exc.errors()]
    return Response(json.dumps({"detail": problems}), status_code=422, media_type="application/json")


async def _data_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """The database cannot store a value, such as text with a null character or a number that is too large."""
    logging.getLogger("acufy").info("Rejected a value: %s", getattr(exc, "orig", exc))
    message = "One of the values is too large or has characters that cannot be saved."
    return JSONResponse(status_code=422, content={"detail": [{"type": "value_error", "loc": [], "msg": message}]})


async def _conflict_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Two people changed the same thing at the same moment, and the database let only one through."""
    logging.getLogger("acufy").info("Conflicting change: %s", getattr(exc, "orig", exc))
    message = "This conflicts with a change someone else just made. Refresh and try again."
    return JSONResponse(status_code=409, content={"detail": message})


async def _database_unavailable_handler(_request: Request, exc: Exception) -> JSONResponse:
    logging.getLogger("acufy").error("The database is unavailable: %s", getattr(exc, "orig", exc))
    return JSONResponse(
        status_code=503, content={"detail": "The service is temporarily unavailable. Please try again."}
    )


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")

    application = FastAPI(
        title="Acufy CRM API",
        description="Multi-tenant CRM with AI agents and human approval for every outbound message.",
        version="1.0.0",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
        lifespan=lifespan,
    )

    # The last middleware added is the outermost one. CORS must wrap auth so that
    # 401/403 responses still carry CORS headers and the browser can read them.
    application.middleware("http")(auth_context_middleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.add_exception_handler(LLMError, _llm_error_handler)
    application.add_exception_handler(RequestValidationError, _validation_error_handler)
    application.add_exception_handler(DataError, _data_error_handler)
    for conflict in (IntegrityError, StaleDataError):
        application.add_exception_handler(conflict, _conflict_handler)
    application.add_exception_handler(OperationalError, _database_unavailable_handler)

    for router in (health_router, unsubscribe_router, api_router, ws_router):
        application.include_router(router)
    return application


app = create_app()
