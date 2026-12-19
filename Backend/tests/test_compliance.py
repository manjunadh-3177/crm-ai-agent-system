"""Rule packs, unsubscribe tokens, sign-in and production settings."""

from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.ai.compliance import OutboundMessage, build_unsubscribe_token, check_outbound, read_unsubscribe_token
from app.core.config import Settings, get_settings
from app.main import app

VALID = OutboundMessage(
    channel="email",
    stage="send",
    recipient="lead@example.com",
    subject="Next steps",
    body="Hi Ada, would a short call this week help?",
    has_consent=True,
    sender_postal_address="1 Test Street",
)


def test_valid_message_passes() -> None:
    assert check_outbound(VALID).passed


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"has_consent": False}, "consent"),
        ({"recipient": None}, "recipient"),
        ({"subject": " "}, "content"),
        ({"body": "Hi"}, "content"),
        ({"body": "Hi Ada, regards from [Your Name]"}, "placeholder"),
        ({"sender_postal_address": None}, "postal_address"),
        ({"body": "We do not serve immigrants at this time."}, "discrimination"),
    ],
)
def test_violations_block(change, rule) -> None:
    result = check_outbound(replace(VALID, **change))
    assert not result.passed
    assert [finding.rule for finding in result.findings] == [rule]


def test_overclaiming_only_warns() -> None:
    result = check_outbound(replace(VALID, body="We guarantee that you will save money."))
    assert result.passed
    assert len(result.warnings) == 1


def test_unknown_rule_pack_is_an_error() -> None:
    with pytest.raises(ValueError):
        check_outbound(VALID, packs=("missing",))


def test_unsubscribe_token_cannot_be_forged() -> None:
    team_id, contact_id = uuid4(), uuid4()
    token = build_unsubscribe_token(team_id=team_id, contact_id=contact_id)
    assert read_unsubscribe_token(token) == (team_id, contact_id)

    other_payload = build_unsubscribe_token(team_id=team_id, contact_id=uuid4()).partition(".")[0]
    for forged in ("", "abc", "é.é", f"{other_payload}.{token.partition('.')[2]}"):
        assert read_unsubscribe_token(forged) is None


def test_production_refuses_development_shortcuts() -> None:
    with pytest.raises(ValidationError, match="AUTH_DISABLED must be false"):
        Settings(app_env="production", auth_disabled=True)


async def test_requests_without_a_token_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "auth_disabled", False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        for path in ("/api/v1/me", "/api/v1/contacts", "/api/v1/export/contacts.csv"):
            assert (await client.get(path)).status_code == 401
