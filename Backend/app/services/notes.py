"""Note service layer."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import emit_event
from app.models import Account, Contact, Deal, Note
from app.schemas.crm import NoteCreate, NoteUpdate
from app.services.audit import log_audit
from app.services.deal_activity import record_deal_activity
from app.services.lookups import require_in_team

_ENTITY_MODELS = {"contact": Contact, "account": Account, "deal": Deal}


async def list_notes(
    db: AsyncSession,
    *,
    team_id: UUID,
    entity_type: str | None = None,
    entity_id: UUID | None = None,
) -> list[Note]:
    """Return notes, newest first."""
    query = select(Note).where(Note.team_id == team_id)
    if entity_type:
        query = query.where(Note.entity_type == entity_type)
    if entity_id:
        query = query.where(Note.entity_id == entity_id)
    result = await db.execute(query.order_by(Note.created_at.desc()).limit(500))
    return list(result.scalars())


async def get_note_or_404(db: AsyncSession, note_id: UUID, *, team_id: UUID) -> Note:
    note = await db.get(Note, note_id)
    if note is None or note.team_id != team_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found.")
    return note


async def create_note(
    db: AsyncSession,
    payload: NoteCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
    actor_type: str = "user",
) -> Note:
    """Add a note to a contact, account or deal."""
    await require_in_team(db, _ENTITY_MODELS[payload.entity_type], payload.entity_id, team_id=team_id)
    note = Note(team_id=team_id, created_by_user_id=actor_id, **payload.model_dump())
    db.add(note)
    await db.flush()
    await _audit(db, note, "note.created", actor_type=actor_type, actor_id=actor_id)
    if actor_type == "user" and payload.entity_type in {"deal", "contact"}:
        await record_deal_activity(db, team_id=team_id, **{f"{payload.entity_type}_id": payload.entity_id})
    await db.commit()
    await emit_event("note.created", {"id": str(note.id), "team_id": str(team_id)})
    return note


async def update_note(
    db: AsyncSession,
    note_id: UUID,
    payload: NoteUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Note:
    """Change a note's text."""
    note = await get_note_or_404(db, note_id, team_id=team_id)
    note.body = payload.body
    await _audit(db, note, "note.updated", actor_id=actor_id)
    await db.commit()
    await emit_event("note.updated", {"id": str(note.id), "team_id": str(team_id)})
    return note


async def delete_note(db: AsyncSession, note_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete a note."""
    note = await get_note_or_404(db, note_id, team_id=team_id)
    await _audit(db, note, "note.deleted", actor_id=actor_id)
    await db.delete(note)
    await db.commit()
    await emit_event("note.deleted", {"id": str(note_id), "team_id": str(team_id)})


async def _audit(
    db: AsyncSession, note: Note, action: str, *, actor_type: str = "user", actor_id: str | None = None
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="note",
        entity_id=str(note.id),
        actor_type=actor_type,
        actor_id=actor_id,
        team_id=note.team_id,
        metadata={f"{note.entity_type}_id": str(note.entity_id)},
    )
