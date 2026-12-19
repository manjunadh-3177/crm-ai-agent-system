"""Database engine, sessions and tenant context."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.core.config import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""

    # Load server-generated values such as updated_at with the INSERT or UPDATE itself.
    # Loading them later would be implicit I/O, which async sessions do not allow.
    __mapper_args__ = {"eager_defaults": True}


engine: AsyncEngine = create_async_engine(
    str(settings.database_url),
    pool_pre_ping=True,
    echo=settings.sql_echo,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

# Tenant sessions also switch to a role that cannot bypass row-level security. The role and the
# policies are created by the first migration.
_SET_TENANT_CONTEXT = text(
    "SELECT set_config('app.current_team_id', :team_id, true), "
    "set_config('app.current_user_id', :user_id, true), "
    "set_config('role', 'acufy_app', true)"
)


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, _transaction: Any, connection: Connection) -> None:
    """Re-apply the tenant context at the start of every transaction.

    The settings are transaction-local, so a pooled connection can never leak one
    tenant's context into another request, and the context survives mid-request commits.
    """
    team_id = session.info.get("team_id")
    if team_id is None:
        return
    connection.execute(
        _SET_TENANT_CONTEXT,
        {"team_id": str(team_id), "user_id": str(session.info.get("user_id") or "system")},
    )


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """Yield a database session scoped to the authenticated team."""
    async with AsyncSessionLocal() as session:
        auth_context = getattr(request.state, "auth_context", None)
        if auth_context is not None:
            session.info["team_id"] = auth_context.team_id
            session.info["user_id"] = auth_context.user_id
        yield session


@asynccontextmanager
async def tenant_session(team_id: UUID, actor_id: str | None = None) -> AsyncIterator[AsyncSession]:
    """Open a session bound to a team for work that happens outside a request."""
    async with AsyncSessionLocal() as session:
        session.info["team_id"] = team_id
        session.info["user_id"] = actor_id
        yield session


async def lock_key(db: AsyncSession, *parts: object) -> None:
    """Serialize work on a logical key until the current transaction ends."""
    key = ":".join(str(part) for part in parts)
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
