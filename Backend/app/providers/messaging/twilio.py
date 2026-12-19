"""Twilio SMS provider and webhook verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
from collections.abc import Iterable

import httpx

from app.providers.messaging.base import SendResult

logger = logging.getLogger("acufy.providers.twilio")
TWILIO_API_BASE = "https://api.twilio.com/2010-04-01"


class TwilioSmsProvider:
    def __init__(self, *, account_sid: str, auth_token: str, from_number: str) -> None:
        self._account_sid = account_sid
        self._auth_token = auth_token
        self.from_number = from_number

    async def send_sms(self, *, to: str, body: str) -> SendResult:
        try:
            async with httpx.AsyncClient(timeout=20.0, auth=(self._account_sid, self._auth_token)) as client:
                response = await client.post(
                    f"{TWILIO_API_BASE}/Accounts/{self._account_sid}/Messages.json",
                    data={"To": to, "From": self.from_number, "Body": body},
                )
        except httpx.HTTPError as exc:
            logger.warning("Twilio request failed: %s", exc)
            return SendResult(False, "twilio", detail="Could not reach the SMS provider.")

        if response.is_error:
            logger.warning("Twilio rejected the message: %s %s", response.status_code, response.text[:500])
            detail = f"The SMS provider rejected the message ({response.status_code})."
            return SendResult(False, "twilio", detail=detail)
        return SendResult(True, "twilio", response.json().get("sid"), f"Sent to {to}.")


def is_valid_twilio_signature(
    *,
    auth_token: str,
    url: str,
    params: Iterable[tuple[str, str]],
    signature: str,
) -> bool:
    """Check X-Twilio-Signature: base64(HMAC-SHA1(url + sorted key/value pairs))."""
    signed = url + "".join(f"{key}{value}" for key, value in sorted(set(params)))
    expected = base64.b64encode(hmac.new(auth_token.encode(), signed.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(expected.encode(), signature.encode())
