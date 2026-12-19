"""Workspace settings and members."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.events import emit_event
from app.models import DealStage, Team, User, UserRole
from app.schemas.crm import TeamUpdate, UserCreate
from app.services.audit import log_audit


async def get_team(db: AsyncSession, *, team_id: UUID) -> Team:
    """Return the caller's team."""
    return await db.get_one(Team, team_id)


async def update_team(db: AsyncSession, payload: TeamUpdate, *, team_id: UUID, actor_id: str) -> Team:
    """Change workspace settings."""
    team = await db.get_one(Team, team_id)
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(team, field, value.strip() or None if isinstance(value, str) else value)
    await log_audit(
        db,
        action="team.updated",
        entity_type="team",
        entity_id=str(team_id),
        actor_type="user",
        actor_id=actor_id,
        team_id=team_id,
        metadata={"updated_fields": sorted(changes)},
    )
    await db.commit()
    return team


def user_query(user_id: str, *, team_id: UUID) -> Select[User]:
    """Select one member of a team."""
    return select(User).where(User.id == UUID(user_id), User.team_id == team_id)


async def list_users(db: AsyncSession, *, team_id: UUID) -> list[User]:
    """Return the people on the team."""
    result = await db.execute(select(User).where(User.team_id == team_id).order_by(User.full_name))
    return list(result.scalars())


async def add_user(db: AsyncSession, payload: UserCreate, *, team_id: UUID, actor_id: str) -> User:
    """Add a person. They join the team when they sign in with this verified address."""
    user = User(team_id=team_id, email=payload.email.lower(), full_name=payload.full_name, role=payload.role)
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        # Row-level security hides other teams, so only the unique index can tell.
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Someone already uses the CRM with this email address."
        ) from exc
    await _record_user_change(db, "user.added", user, actor_id=actor_id)
    await db.commit()
    return user


async def change_user_role(db: AsyncSession, user_id: UUID, role: UserRole, *, team_id: UUID, actor_id: str) -> User:
    """Change what a person may do. It applies from their next request."""
    user = await _lock_other_user(db, user_id, team_id=team_id, actor_id=actor_id)
    user.role = role
    await _record_user_change(db, "user.role_changed", user, actor_id=actor_id)
    await db.commit()
    await emit_event("team.members_changed", {"team_id": str(team_id)})
    return user


async def remove_user(db: AsyncSession, user_id: UUID, *, team_id: UUID, actor_id: str) -> None:
    """Remove a person. Their deals stay and have no owner."""
    user = await _lock_other_user(db, user_id, team_id=team_id, actor_id=actor_id)
    await _record_user_change(db, "user.removed", user, actor_id=actor_id)
    await db.delete(user)
    await db.commit()
    await emit_event("team.members_changed", {"team_id": str(team_id)})


async def _lock_other_user(db: AsyncSession, user_id: UUID, *, team_id: UUID, actor_id: str) -> User:
    """Load a team member to change.

    Nobody can change themselves, and the actor must still be an admin once earlier changes
    are done. Together these rules always leave the team with an admin.
    """
    if str(user_id) == actor_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Ask another admin to change or remove your own account."
        )
    await lock_key(db, "team-members", team_id)
    actor = await db.scalar(user_query(actor_id, team_id=team_id))
    if actor is None or actor.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only admins can manage people.")
    user = await db.scalar(user_query(str(user_id), team_id=team_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user


async def _record_user_change(db: AsyncSession, action: str, user: User, *, actor_id: str) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="user",
        entity_id=str(user.id),
        actor_type="user",
        actor_id=actor_id,
        team_id=user.team_id,
        metadata={"email": user.email, "role": UserRole(user.role).value},
    )


async def list_stages(db: AsyncSession, *, team_id: UUID) -> list[DealStage]:
    """Return the pipeline stages in order."""
    result = await db.execute(select(DealStage).where(DealStage.team_id == team_id).order_by(DealStage.position))
    return list(result.scalars())
