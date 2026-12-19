"""Consent history and compliance decisions."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import JSON, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.core.db import Base
from app.models.mixins import CreatedAtMixin, UUIDPrimaryKeyMixin


class ConsentRecord(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Append-only history of consent being granted or withdrawn."""

    __tablename__ = "consent_records"

    team_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)  # email, sms
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # user, import, unsubscribe_link, sms_keyword
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ComplianceCheck(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Result of running the rule packs against an outbound message."""

    __tablename__ = "compliance_checks"

    team_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    contact_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    approval_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        ForeignKey("agent_approvals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)  # draft, send
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # [{"rule": str, "severity": "block" | "warn", "message": str}]
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
