"""Deal model."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.core.db import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.contact import Contact
    from app.models.deal_contact_role import DealContactRole
    from app.models.deal_line_item import DealLineItem
    from app.models.deal_stage import DealStage
    from app.models.team import Team
    from app.models.user import User


class Deal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Deal supporting both B2B (account) and B2C (contact only) shapes."""

    __tablename__ = "deals"
    __table_args__ = (
        CheckConstraint(
            "contact_id IS NOT NULL OR account_id IS NOT NULL",
            name="ck_deals_contact_or_account_required",
        ),
        CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 100)",
            name="ck_deals_probability_range",
        ),
    )

    team_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    probability: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    stage_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("deal_stages.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    account_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Last time a person or the customer did something on this deal. Agents never
    # touch it, so scoring a deal does not make the deal look active.
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    # When the deal entered a closed stage; cleared if it is reopened.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    deal_health: Mapped[str] = mapped_column(String(20), nullable=False, default="healthy")  # healthy, at_risk, stalled
    deal_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    team: Mapped[Team] = relationship("Team")
    owner: Mapped[User | None] = relationship("User")
    stage: Mapped[DealStage] = relationship("DealStage")
    contact: Mapped[Contact | None] = relationship("Contact", back_populates="deals")
    account: Mapped[Account | None] = relationship("Account", back_populates="deals")
    line_items: Mapped[list[DealLineItem]] = relationship(
        "DealLineItem",
        back_populates="deal",
        cascade="all, delete-orphan",
    )
    stakeholders: Mapped[list[DealContactRole]] = relationship(
        "DealContactRole",
        back_populates="deal",
        cascade="all, delete-orphan",
    )
