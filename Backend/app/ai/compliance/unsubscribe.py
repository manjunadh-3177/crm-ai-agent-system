"""Signed unsubscribe links."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from urllib.parse import urlencode
from uuid import UUID

from app.core.config import get_settings


def _signature(payload: bytes) -> bytes:
    key = get_settings().app_secret_key.get_secret_value().encode()
    return hmac.new(key, b"unsubscribe:" + payload, hashlib.sha256).digest()


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def build_unsubscribe_token(*, team_id: UUID, contact_id: UUID) -> str:
    """Create a token that only this server can issue. It does not expire: opting out must always work."""
    payload = team_id.bytes + contact_id.bytes
    return f"{_encode(payload)}.{_encode(_signature(payload))}"


def read_unsubscribe_token(token: str) -> tuple[UUID, UUID] | None:
    """Return (team_id, contact_id), or None when the token is malformed or forged."""
    encoded_payload, _, encoded_signature = token.partition(".")
    try:
        payload = _decode(encoded_payload)
        signature = _decode(encoded_signature)
    except (binascii.Error, ValueError):
        return None
    if len(payload) != 32 or not hmac.compare_digest(signature, _signature(payload)):
        return None
    return UUID(bytes=payload[:16]), UUID(bytes=payload[16:])


def build_unsubscribe_url(*, team_id: UUID, contact_id: UUID) -> str:
    base_url = get_settings().public_api_url.rstrip("/")
    query = urlencode({"token": build_unsubscribe_token(team_id=team_id, contact_id=contact_id)})
    return f"{base_url}/unsubscribe?{query}"
