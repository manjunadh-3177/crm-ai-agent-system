"""From a new lead to a sent message, with a person in between."""

import base64
import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import update

from app.ai.compliance import build_unsubscribe_url
from app.core.config import get_settings
from app.core.db import tenant_session
from app.models import AgentApproval
from app.services import approvals, delivery


async def _only_approval(workspace):
    approvals = await workspace.call("GET", "/approvals")
    assert len(approvals) == 1
    return approvals[0]


async def test_new_lead_is_drafted_approved_and_sent(workspace) -> None:
    contact = await workspace.add_contact()
    approval = await _only_approval(workspace)
    assert approval["contact_id"] == contact["id"]
    assert approval["source"] == "intro"
    assert await workspace.call("GET", "/emails") == []

    await workspace.call("POST", f"/approvals/{approval['id']}/approve")

    assert await workspace.call("GET", "/approvals") == []
    [decided] = await workspace.call("GET", "/approvals/history")
    assert (decided["status"], decided["execution_status"]) == ("approved", "sent")
    [email] = await workspace.call("GET", "/emails")
    assert email["recipient_email"] == contact["email"]
    assert "1 Test Street" in email["body"]
    assert "/unsubscribe?token=" in email["body"]
    [run] = (await workspace.call("GET", "/agents"))["runs"]
    assert (run["graph_name"], run["status"]) == ("lead_intake", "completed")
    actions = {log["action"] for log in await workspace.call("GET", "/audit-logs")}
    assert {"contact.created", "approval.created", "approval.approved", "email.sent"} <= actions


async def test_approving_twice_sends_once(workspace) -> None:
    await workspace.add_contact()
    approval = await _only_approval(workspace)
    await workspace.call("POST", f"/approvals/{approval['id']}/approve")
    await workspace.call("POST", f"/approvals/{approval['id']}/approve", expect=409)
    await workspace.call("POST", f"/approvals/{approval['id']}/retry", expect=409)
    assert len(await workspace.call("GET", "/emails")) == 1


async def test_interrupted_delivery_is_reported_and_not_sent_again_by_itself(
    workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Killed(BaseException):
        """The process dies while the provider is being called."""

    class DyingProvider:
        async def send_email(self, **_kwargs: object) -> None:
            raise Killed

    await workspace.add_contact()
    approval = await _only_approval(workspace)
    path = f"/approvals/{approval['id']}"
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "get_email_provider", DyingProvider)
        patch.setattr(approvals, "dispatch_job", AsyncMock())  # Deliver below instead of in the background.
        await workspace.call("POST", f"{path}/approve")
        async with tenant_session(workspace.team_id) as db:
            with pytest.raises(Killed):
                await delivery.deliver_approval(db, approval_id=UUID(approval["id"]), team_id=workspace.team_id)

    async with tenant_session(workspace.team_id) as db:
        again = await delivery.deliver_approval(db, approval_id=UUID(approval["id"]), team_id=workspace.team_id)
        assert again["status"] == "skipped"
        long_ago = datetime.now(UTC) - timedelta(days=1)
        await db.execute(
            update(AgentApproval).where(AgentApproval.id == UUID(approval["id"])).values(updated_at=long_ago)
        )
        await db.commit()
    await delivery.fail_stuck_deliveries()
    [item] = await workspace.call("GET", "/approvals/history")
    assert item["execution_status"] == "failed"
    assert "may already have been sent" in item["execution_detail"]
    assert await workspace.call("GET", "/emails") == []

    await workspace.call("POST", f"{path}/retry")
    assert len(await workspace.call("GET", "/emails")) == 1


async def test_rejected_draft_is_never_sent(workspace) -> None:
    await workspace.add_contact()
    approval = await _only_approval(workspace)
    await workspace.call("POST", f"/approvals/{approval['id']}/reject", json={"notes": "Not now"})
    assert await workspace.call("GET", "/emails") == []


async def test_no_draft_without_consent(workspace) -> None:
    await workspace.add_contact(consent_email=False)
    assert await workspace.call("GET", "/approvals") == []


async def test_sending_needs_a_postal_address(make_workspace) -> None:
    workspace = await make_workspace(postal_address=None)
    await workspace.add_contact()
    approval = await _only_approval(workspace)
    body = await workspace.call("POST", f"/approvals/{approval['id']}/approve", expect=409)
    assert "postal address" in body["detail"]
    assert len(await workspace.call("GET", "/approvals")) == 1


async def test_edited_text_is_what_gets_sent(workspace) -> None:
    await workspace.add_contact()
    approval = await _only_approval(workspace)
    draft = {"subject": "A better subject", "body": "Hi Ada, could we talk on Thursday?"}
    await workspace.call("PATCH", f"/approvals/{approval['id']}/draft", json=draft)
    await workspace.call("POST", f"/approvals/{approval['id']}/approve")
    [email] = await workspace.call("GET", "/emails")
    assert email["subject"] == draft["subject"]
    assert draft["body"] in email["body"]


async def test_unsubscribe_needs_a_click_and_then_blocks_sending(workspace) -> None:
    contact = await workspace.add_contact()
    approval = await _only_approval(workspace)
    url = urlsplit(build_unsubscribe_url(team_id=workspace.team_id, contact_id=UUID(contact["id"])))
    path = f"{url.path}?{url.query}"

    async def has_consent() -> bool:
        return (await workspace.call("GET", "/contacts"))[0]["consent_email"]

    assert (await workspace.client.get(path)).status_code == 200
    assert await has_consent()
    assert (await workspace.client.post(path)).status_code == 200
    assert not await has_consent()
    await workspace.call("POST", f"/approvals/{approval['id']}/approve", expect=409)


async def test_approving_for_sms_sends_a_text_and_no_email(workspace) -> None:
    await workspace.add_contact(phone="+14155550123", consent_sms=True)
    approval = await _only_approval(workspace)
    await workspace.call("POST", f"/approvals/{approval['id']}/approve", json={"channel": "sms"})
    [text] = await workspace.call("GET", "/sms")
    assert text["body"].endswith("Reply STOP to opt out.")
    assert await workspace.call("GET", "/emails") == []


async def test_deal_in_proposal_stage_gets_a_proposal_and_a_draft(workspace) -> None:
    contact = await workspace.add_contact(consent_email=False)
    deal = await workspace.call(
        "POST",
        "/deals",
        json={
            "name": "Pilot",
            "amount": "5000",
            "stage_id": str(workspace.stages["Lead"]),
            "contact_id": contact["id"],
        },
        expect=201,
    )
    await workspace.call("PATCH", f"/contacts/{contact['id']}", json={"consent_email": True})
    await workspace.call(
        "PATCH", f"/deals/{deal['id']}/stage", json={"stage_id": str(workspace.stages["Proposal"])}
    )
    [proposal] = await workspace.call("GET", f"/deals/{deal['id']}/proposals")
    assert "Pilot" in proposal["title"]
    assert (await _only_approval(workspace))["source"] == "proposal"


def _sign(url: str, params: dict[str, str], token: str) -> str:
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()).decode()


async def test_signed_stop_text_withdraws_sms_consent(workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    url = "https://crm.example.com/api/v1/twilio/webhook"
    monkeypatch.setattr(settings, "twilio_auth_token", SecretStr("token"))
    monkeypatch.setattr(settings, "twilio_inbound_webhook_url", url)
    phone = f"+1415555{workspace.team_id.int % 9000 + 1000}"
    await workspace.add_contact(phone=phone, consent_sms=True)
    params = {"From": phone, "To": "+15005550006", "Body": "Stop", "MessageSid": f"SM{workspace.team_id.hex}"}

    unsigned = await workspace.client.post("/api/v1/twilio/webhook", data=params)
    assert unsigned.status_code == 403
    for _ in range(2):  # Twilio retries; the message must be stored once.
        signed = await workspace.client.post(
            "/api/v1/twilio/webhook", data=params, headers={"X-Twilio-Signature": _sign(url, params, "token")}
        )
        assert signed.status_code == 200

    assert not (await workspace.call("GET", "/contacts"))[0]["consent_sms"]
    assert len(await workspace.call("GET", "/sms")) == 1
