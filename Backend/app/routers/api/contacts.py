"""Contact routes."""

from uuid import UUID

from fastapi import APIRouter, status

from app.models import Contact
from app.routers.deps import CurrentUser, Db
from app.schemas.ai import ContactMemoryResponse
from app.schemas.crm import BulkDeleteRequest, BulkOperationResponse, ContactCreate, ContactRead, ContactUpdate
from app.services import contacts
from app.services.lead_context import get_contact_memory

router = APIRouter(prefix="/contacts", tags=["contacts"])


@router.get("", response_model=list[ContactRead])
async def get_contacts(db: Db, auth: CurrentUser) -> list[Contact]:
    """Return all contacts."""
    return await contacts.list_contacts(db, team_id=auth.team_id)


@router.post("", response_model=ContactRead, status_code=status.HTTP_201_CREATED)
async def post_contact(payload: ContactCreate, db: Db, auth: CurrentUser) -> Contact:
    """Create a contact and start the lead workflow."""
    return await contacts.create_contact(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/bulk-delete", response_model=BulkOperationResponse)
async def post_bulk_delete(payload: BulkDeleteRequest, db: Db, auth: CurrentUser) -> BulkOperationResponse:
    """Delete several contacts."""
    return await contacts.bulk_delete_contacts(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{contact_id}", response_model=ContactRead)
async def patch_contact(contact_id: UUID, payload: ContactUpdate, db: Db, auth: CurrentUser) -> Contact:
    """Change a contact."""
    return await contacts.update_contact(db, contact_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_contact(contact_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete a contact."""
    await contacts.delete_contact(db, contact_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/{contact_id}/memory", response_model=ContactMemoryResponse)
async def get_memory(contact_id: UUID, db: Db, auth: CurrentUser) -> ContactMemoryResponse:
    """Return relationship facts derived from the contact's history."""
    return await get_contact_memory(db, contact_id, team_id=auth.team_id)
