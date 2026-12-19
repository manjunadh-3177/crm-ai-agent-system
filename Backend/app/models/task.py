"""Task model."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.core.db import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.contact import Contact
    from app.models.deal import Deal


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """CRM task within a team."""

    __tablename__ = "tasks"

    team_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    priority: Mapped[str] = mapped_column(
        String(10), nullable=False, default="med"
    )  # low, med, high
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open"
    )  # open, done, cancelled

    assigned_user_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Set by agents so a repeated signal does not create a second open task.
    agent_key: Mapped[str | None] = mapped_column(String(100), nullable=True)

    contact_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    deal_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("deals.id", ondelete="SET NULL"),
        nullable=True,
    )
    account_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )

    contact: Mapped[Contact | None] = relationship("Contact")
    deal: Mapped[Deal | None] = relationship("Deal")
    account: Mapped[Account | None] = relationship("Account")
