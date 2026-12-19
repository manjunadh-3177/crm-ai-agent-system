"""Team model."""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Team(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tenant root for CRM data."""

    __tablename__ = "teams"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    timezone: Mapped[str] = mapped_column(String(100), nullable=False, default="UTC")
    # CAN-SPAM requires a physical postal address in every commercial email.
    postal_address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    email_signature: Mapped[str | None] = mapped_column(String(1000), nullable=True)
