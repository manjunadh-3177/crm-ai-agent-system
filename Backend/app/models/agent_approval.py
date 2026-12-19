"""Human-in-the-loop approval records for AI drafts."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.core.db import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.contact import Contact
    from app.models.deal import Deal
    from app.models.email_draft import EmailDraft


class AgentApproval(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Approval gate for external-facing AI actions."""

    __tablename__ = "agent_approvals"
    __table_args__ = (Index("ix_agent_approvals_team_status", "team_id", "status"),)

    team_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Delivery channel: email, or sms when the reviewer chooses to text instead.
    type: Mapped[str] = mapped_column(String(50), nullable=False, default="email")
    # Why the draft exists: intro, follow_up, nurture, proposal, automation, manual
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    contact_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    deal_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("deals.id", ondelete="SET NULL"),
        nullable=True,
    )
    draft_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("email_drafts.id", ondelete="CASCADE"),
        nullable=False,
    )
    # pending, approved, rejected
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # queued, sending, sent, failed, blocked, cancelled
    execution_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    execution_detail: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    contact: Mapped[Contact] = relationship("Contact")
    deal: Mapped[Deal | None] = relationship("Deal")
    draft: Mapped[EmailDraft] = relationship("EmailDraft")
