"""Providers that simulate delivery, for development and demos."""

from __future__ import annotations

import logging
from uuid import uuid4

from app.providers.messaging.base import EmailContent, SendResult

logger = logging.getLogger("acufy.providers.stub")


class StubEmailProvider:
    async def send_email(self, *, to: str, content: EmailContent, idempotency_key: str) -> SendResult:
        logger.info("Simulated email to %s: %s (%s)", to, content.subject, idempotency_key)
        return SendResult(True, "stub", f"stub-{uuid4()}", "Simulated delivery. No email was sent.")


class StubSmsProvider:
    from_number = "+15005550006"

    async def send_sms(self, *, to: str, body: str) -> SendResult:
        logger.info("Simulated SMS to %s (%d characters)", to, len(body))
        return SendResult(True, "stub", f"stub-{uuid4()}", "Simulated delivery. No text was sent.")
