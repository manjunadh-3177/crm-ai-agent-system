"""Acufy CRM FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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

    for router in (health_router, unsubscribe_router, api_router, ws_router):
        application.include_router(router)
    return application


app = create_app()
