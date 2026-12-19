"""Hostile input, simultaneous changes, and access checks on every route."""

import asyncio
from uuid import uuid4

import pytest

from app.core import auth
from app.core.config import get_settings
from app.main import app

ROUTES = [
    (method.upper(), path)
    for path, operations in app.openapi()["paths"].items()
    for method in operations
    if path.startswith("/api/v1/") and path != "/api/v1/twilio/webhook"
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_every_route_needs_a_signed_in_user(method, path, monkeypatch: pytest.MonkeyPatch, anonymous) -> None:
    monkeypatch.setattr(get_settings(), "auth_disabled", False)
    for name in ("{entity}", "{agent_name}"):
        path = path.replace(name, "contacts")
    path = "/".join(str(uuid4()) if part.startswith("{") else part for part in path.split("/"))
    assert (await anonymous.request(method, path)).status_code == 401
    assert auth.OPEN_PATHS.isdisjoint({path})


async def _records(workspace) -> dict[str, str]:
    """Create one record of every kind and return its id by path parameter."""
    contact = await workspace.add_contact(phone="+12025550123", consent_sms=True)
    account = await workspace.call("POST", "/accounts", json={"name": "Secret Inc"}, expect=201)
    product = await workspace.call(
        "POST", "/products", json={"name": "P", "sku": uuid4().hex, "price": "10.10"}, expect=201
    )
    stage_id = str(workspace.stages["Lead"])
    links = {"contact_id": contact["id"], "account_id": account["id"]}
    deal = await workspace.call("POST", "/deals", json={"name": "Secret", "stage_id": stage_id, **links}, expect=201)
    line = {"product_id": product["id"], "quantity": 1}
    deal = await workspace.call("POST", f"/deals/{deal['id']}/line-items", json=line, expect=201)
    stakeholder = await workspace.call(
        "POST",
        f"/deals/{deal['id']}/stakeholders",
        json={"contact_id": contact["id"], "role": "champion"},
        expect=201,
    )
    task = await workspace.call("POST", "/tasks", json={"title": "Secret"}, expect=201)
    note = {"entity_type": "contact", "entity_id": contact["id"], "body": "Secret"}
    meeting = {"title": "Secret", "starts_at": "2030-01-07T10:00:00Z", "ends_at": "2030-01-07T11:00:00Z"}
    sms = {"to_number": "+12025550123", "body": "Hi", "contact_id": contact["id"]}
    return {
        "contact_id": contact["id"],
        "account_id": account["id"],
        "product_id": product["id"],
        "deal_id": deal["id"],
        "line_item_id": deal["line_items"][0]["id"],
        "stakeholder_id": stakeholder["id"],
        "task_id": task["id"],
        "note_id": (await workspace.call("POST", "/notes", json=note, expect=201))["id"],
        "meeting_id": (await workspace.call("POST", "/meetings", json=meeting, expect=201))["id"],
        "sms_id": (await workspace.call("POST", "/sms", json=sms, expect=201))["id"],
        "approval_id": (await workspace.call("GET", "/approvals"))[0]["id"],
        "run_id": (await workspace.call("GET", "/agents"))["runs"][0]["id"],
        "notification_id": (await workspace.call("GET", "/notifications"))[0]["id"],
        "stage_id": stage_id,
    }


async def test_no_route_reaches_another_teams_records(make_workspace) -> None:
    owner, stranger = await make_workspace(), await make_workspace()
    ids = await _records(owner)
    bodies = {
        "role": "champion",
        "subject": "S",
        "body": "B",
        "product_id": ids["product_id"],
        "quantity": 1,
        "contact_id": ids["contact_id"],
        "stage_id": ids["stage_id"],
    }
    checked = 0
    for method, path in ROUTES:
        if "{" not in path or "{entity}" in path or "{agent_name}" in path or "{rule_id}" in path:
            continue
        if "{user_id}" in path:  # Covered in test_members.py.
            continue
        response = await stranger.client.request(
            method, path.format(**ids), json=bodies if method in {"POST", "PATCH"} else None
        )
        assert response.status_code == 404, (method, path, response.status_code, response.text)
        checked += 1
    assert checked > 35

    # The records are also invisible in every list, and cannot be linked to.
    for path in ("/contacts", "/accounts", "/deals", "/products", "/tasks", "/meetings", "/sms", "/approvals"):
        assert await stranger.call("GET", path) == []
    for field in ("contact_id", "deal_id", "account_id"):
        await stranger.call("POST", "/tasks", json={"title": "T", field: ids[field]}, expect=404)


@pytest.mark.parametrize("body", [r'{"name": "a\u0000b"}', r'{"name": "\ud800"}', '{"name": NaN}', "{"])
async def test_text_that_cannot_be_stored_is_refused(workspace, body) -> None:
    headers = {"content-type": "application/json"}
    body = await workspace.call("POST", "/accounts", content=body, headers=headers, expect=422)
    assert body["detail"][0]["msg"]


@pytest.mark.parametrize("due_at", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59Z"])
async def test_dates_that_would_break_lists_are_refused(workspace, due_at) -> None:
    await workspace.call("POST", "/tasks", json={"title": "T", "due_at": due_at}, expect=422)


async def test_numbers_that_do_not_fit_are_refused(workspace) -> None:
    ids = await _records(workspace)
    line = {"product_id": ids["product_id"], "quantity": "9999999999", "unit_price": "9999999999"}
    await workspace.call("POST", f"/deals/{ids['deal_id']}/line-items", json=line, expect=422)


async def test_simultaneous_duplicates_create_one_record(workspace) -> None:
    contact = {"first_name": "A", "last_name": "B", "email": "same@example.com"}
    responses = await asyncio.gather(*(workspace.client.post("/api/v1/contacts", json=contact) for _ in range(6)))
    assert sorted(response.status_code for response in responses) == [201, 409, 409, 409, 409, 409]


async def test_simultaneous_line_items_all_count(workspace) -> None:
    ids = await _records(workspace)
    path, line = f"/api/v1/deals/{ids['deal_id']}/line-items", {"product_id": ids["product_id"], "quantity": 1}
    responses = await asyncio.gather(*(workspace.client.post(path, json=line) for _ in range(6)))
    assert {response.status_code for response in responses} == {201}
    assert (await workspace.call("GET", f"/deals/{ids['deal_id']}"))["amount"] == "70.70"


async def test_editing_while_someone_deletes_is_not_a_crash(workspace) -> None:
    for _ in range(5):
        path = f"/api/v1/contacts/{(await workspace.add_contact(consent_email=False))['id']}"
        edits = [workspace.client.patch(path, json={"job_title": "CTO"}) for _ in range(3)]
        responses = await asyncio.gather(*edits, workspace.client.delete(path))
        assert all(response.status_code < 500 for response in responses)


async def test_a_large_file_without_the_needed_columns_is_refused_at_once(workspace) -> None:
    content = "company\n" + ("x" * 200 + "\n") * 1_000
    body = await workspace.call("POST", "/import/contacts", files={"file": ("a.csv", content)}, expect=400)
    assert "email" in body["detail"]


async def test_semicolon_files_and_bad_rows(workspace) -> None:
    content = "email;first_name;last_name\nzoe@example.com;Zo\u00eb;B\nbad@example.com;A\x00;B\n"
    result = await workspace.call("POST", "/import/contacts", files={"file": ("a.csv", content.encode())})
    assert (result["created"], result["failed"]) == (1, 1)
