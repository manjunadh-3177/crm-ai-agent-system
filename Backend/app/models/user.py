"""User model."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import Enum as SqlEnum
from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.core.db import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class UserRole(StrEnum):
    """Allowed CRM user roles."""

    ADMIN = "admin"
    MANAGER = "manager"
    REP = "rep"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """CRM user belonging to a team."""

    __tablename__ = "users"
    # Sign-in looks users up by email, so an address must map to exactly one user.
    __table_args__ = (Index("uq_users_email", text("lower(email)"), unique=True),)

    team_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SqlEnum(UserRole, name="user_role", values_callable=lambda roles: [role.value for role in roles]),
        nullable=False,
        default=UserRole.REP,
    )
