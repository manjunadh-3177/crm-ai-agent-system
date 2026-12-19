"""Note routes."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, status

from app.models import Note
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import NoteCreate, NoteOut, NoteUpdate
from app.services import notes

router = APIRouter(prefix="/notes", tags=["notes"])


@router.get("", response_model=list[NoteOut])
async def get_notes(
    db: Db,
    auth: CurrentUser,
    entity_type: Literal["contact", "account", "deal"] | None = None,
    entity_id: UUID | None = None,
) -> list[Note]:
    """Return notes, optionally for one record."""
    return await notes.list_notes(db, team_id=auth.team_id, entity_type=entity_type, entity_id=entity_id)


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
async def post_note(payload: NoteCreate, db: Db, auth: CurrentUser) -> Note:
    """Add a note."""
    return await notes.create_note(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{note_id}", response_model=NoteOut)
async def patch_note(note_id: UUID, payload: NoteUpdate, db: Db, auth: CurrentUser) -> Note:
    """Change a note."""
    return await notes.update_note(db, note_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(note_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete a note."""
    await notes.delete_note(db, note_id, team_id=auth.team_id, actor_id=auth.user_id)
