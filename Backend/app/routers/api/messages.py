"""Email history, text messages and the inbound Twilio webhook."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response, status

from app.models import EmailMessage, SMSMessage
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import (
    EmailMessageRead,
    SMSAssignContactRequest,
    SMSCreateTaskRequest,
    SMSMessageRead,
    SMSMessageSend,
)
from app.services import sms
from app.services.emails import list_emails

router = APIRouter(tags=["messages"])


@router.get("/emails", response_model=list[EmailMessageRead])
async def get_emails(
    db: Db,
    auth: CurrentUser,
    contact_id: UUID | None = None,
    deal_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[EmailMessage]:
    """Return sent and failed emails, newest first."""
    return await list_emails(
        db, team_id=auth.team_id, contact_id=contact_id, deal_id=deal_id, limit=limit, offset=offset
    )


@router.get("/sms", response_model=list[SMSMessageRead])
async def get_sms(
    db: Db,
    auth: CurrentUser,
    direction: Literal["inbound", "outbound"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[SMSMessage]:
    """Return text messages, newest first."""
    return await sms.list_sms(db, team_id=auth.team_id, direction=direction, limit=limit)


@router.post("/sms", response_model=SMSMessageRead, status_code=status.HTTP_201_CREATED)
async def post_sms(payload: SMSMessageSend, db: Db, auth: CurrentUser) -> SMSMessage:
    """Send a text that a person wrote."""
    return await sms.send_sms(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/sms/{sms_id}/read", response_model=SMSMessageRead)
async def post_sms_read(sms_id: UUID, db: Db, auth: CurrentUser) -> SMSMessage:
    """Mark a text as read."""
    return await sms.mark_sms_read(db, sms_id, team_id=auth.team_id)


@router.post("/sms/{sms_id}/contact", response_model=SMSMessageRead)
async def post_sms_contact(
    sms_id: UUID, payload: SMSAssignContactRequest, db: Db, auth: CurrentUser
) -> SMSMessage:
    """Link a text to a contact."""
    return await sms.assign_sms_contact(db, sms_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/sms/{sms_id}/task", status_code=status.HTTP_201_CREATED)
async def post_sms_task(
    sms_id: UUID, payload: SMSCreateTaskRequest, db: Db, auth: CurrentUser
) -> dict[str, str]:
    """Turn a text into a task."""
    return await sms.create_task_from_sms(db, sms_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/twilio/webhook")
async def post_twilio_webhook(request: Request) -> Response:
    """Receive an inbound text. Twilio signs the request, so no session is needed."""
    await sms.receive_twilio_message(request)
    return Response(content="<Response></Response>", media_type="application/xml")
