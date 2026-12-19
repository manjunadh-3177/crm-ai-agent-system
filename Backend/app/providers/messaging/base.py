"""Messaging provider interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class SendResult:
    """Normalized outcome of an outbound message."""

    success: bool
    provider: str
    message_id: str | None = None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class EmailContent:
    subject: str
    text: str
    html: str
    unsubscribe_url: str


class EmailProvider(Protocol):
    async def send_email(self, *, to: str, content: EmailContent, idempotency_key: str) -> SendResult:
        """Deliver one email. Delivery problems are returned, not raised."""
        ...


class SmsProvider(Protocol):
    from_number: str

    async def send_sms(self, *, to: str, body: str) -> SendResult:
        """Deliver one text message. Delivery problems are returned, not raised."""
        ...
