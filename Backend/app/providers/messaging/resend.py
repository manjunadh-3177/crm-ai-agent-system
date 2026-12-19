"""Resend email provider."""

from __future__ import annotations

import logging

import httpx

from app.providers.messaging.base import EmailContent, SendResult

logger = logging.getLogger("acufy.providers.resend")


class ResendEmailProvider:
    def __init__(self, *, api_key: str, from_email: str, redirect_to: str | None = None) -> None:
        self._api_key = api_key
        self._from_email = from_email
        self._redirect_to = redirect_to

    async def send_email(self, *, to: str, content: EmailContent, idempotency_key: str) -> SendResult:
        recipient = self._redirect_to or to
        payload = {
            "from": self._from_email,
            "to": [recipient],
            "subject": content.subject,
            "text": content.text,
            "html": content.html,
            "headers": {
                "List-Unsubscribe": f"<{content.unsubscribe_url}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            },
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {self._api_key}", "Idempotency-Key": idempotency_key},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            logger.warning("Resend request failed: %s", exc)
            return SendResult(False, "resend", detail="Could not reach the email provider.")

        if response.is_error:
            logger.warning("Resend rejected the email: %s %s", response.status_code, response.text[:500])
            detail = f"The email provider rejected the message ({response.status_code})."
            return SendResult(False, "resend", detail=detail)

        detail = f"Sent to the test inbox {recipient} instead of {to}." if self._redirect_to else f"Sent to {to}."
        return SendResult(True, "resend", str(response.json().get("id") or "") or None, detail)
