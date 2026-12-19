"""Everyday CRM work through the API."""

import pytest

READ_PATHS = (
    "/me",
    "/team",
    "/users",
    "/stages",
    "/contacts",
    "/accounts",
    "/deals",
    "/products",
    "/tasks",
    "/tasks/my",
    "/meetings",
    "/meetings/upcoming",
    "/notes",
    "/emails",
    "/sms",
    "/approvals",
    "/approvals/history",
    "/agents",
    "/agents/events",
    "/agents/jobs",
    "/automations",
    "/notifications",
    "/notifications/unread-count",
    "/activity-feed",
    "/audit-logs",
    "/reports/summary",
    "/reports/pipeline",
    "/reports/performance",
    "/ai/forecast",
)


async def test_every_page_loads_with_sample_data(workspace) -> None:
    await workspace.call("POST", "/team/sample-data", expect=204)
    for path in READ_PATHS:
        await workspace.call("GET", path)
    await workspace.call("POST", "/team/sample-data", expect=409)

    for contact in await workspace.call("GET", "/contacts"):
        await workspace.call("GET", f"/contacts/{contact['id']}/memory")
    for account in await workspace.call("GET", "/accounts"):
        await workspace.call("GET", f"/accounts/{account['id']}")
    for deal in await workspace.call("GET", "/deals"):
        await workspace.call("GET", f"/deals/{deal['id']}/timeline")


async def test_every_agent_runs_over_sample_data(workspace) -> None:
    await workspace.call("POST", "/team/sample-data", expect=204)
    console = await workspace.call("GET", "/agents")
    names = [agent["name"] for agent in console["agents"]]
    assert len(names) == 5
    for name in (*names, "pipeline_review"):
        await workspace.call("POST", f"/agents/{name}/run", expect=202)
    console = await workspace.call("GET", "/agents")
    assert all(agent["runs_today"] for agent in console["agents"])
    runs = console["runs"]
    assert set(names) <= {run["graph_name"] for run in runs}
    assert [run["error"] for run in runs if run["status"] == "failed"] == []
    await workspace.call("POST", "/agents/Unknown/run", expect=404)


async def test_duplicate_contacts_are_rejected(workspace) -> None:
    contact = await workspace.add_contact()
    duplicate = {"first_name": "A", "last_name": "B", "email": contact["email"].upper()}
    await workspace.call("POST", "/contacts", json=duplicate, expect=409)


async def test_new_phone_number_needs_new_consent(workspace) -> None:
    contact = await workspace.add_contact(phone="+14155550111", consent_sms=True)
    changed = await workspace.call("PATCH", f"/contacts/{contact['id']}", json={"phone": "+14155550112"})
    assert changed["consent_sms"] is False


async def test_deal_amount_follows_line_items(workspace) -> None:
    contact = await workspace.add_contact(consent_email=False)
    product = await workspace.call(
        "POST", "/products", json={"name": "Plan", "sku": "PLAN", "price": "100.50"}, expect=201
    )
    deal = await workspace.call(
        "POST",
        "/deals",
        json={"name": "Deal", "stage_id": str(workspace.stages["Lead"]), "contact_id": contact["id"]},
        expect=201,
    )
    deal = await workspace.call(
        "POST", f"/deals/{deal['id']}/line-items", json={"product_id": product["id"], "quantity": 3}, expect=201
    )
    assert deal["amount"] == "301.50"
    await workspace.call("DELETE", f"/products/{product['id']}", expect=409)
    item_id = deal["line_items"][0]["id"]
    deal = await workspace.call("DELETE", f"/deals/{deal['id']}/line-items/{item_id}")
    assert deal["amount"] is None


async def test_won_deals_count_in_the_month_they_close(workspace) -> None:
    contact = await workspace.add_contact(consent_email=False)
    deal = await workspace.call(
        "POST",
        "/deals",
        json={"name": "Win", "amount": "900", "stage_id": str(workspace.stages["Lead"]), "contact_id": contact["id"]},
        expect=201,
    )
    moved = await workspace.call(
        "POST", "/deals/bulk-stage", json={"ids": [deal["id"]], "stage_id": str(workspace.stages["Won"])}
    )
    assert moved == {"processed": 1, "skipped": 0}
    summary = await workspace.call("GET", "/reports/summary")
    assert (summary["won_deals"], summary["open_deals"]) == (1, 0)
    assert (await workspace.call("GET", "/reports/performance"))["won_revenue"] == "900.00"

    reopened = await workspace.call(
        "PATCH", f"/deals/{deal['id']}", json={"stage_id": str(workspace.stages["Lead"])}
    )
    assert (reopened["closed_at"], reopened["probability"]) == (None, None)


async def test_contact_import_reports_each_row_and_does_not_assume_consent(workspace) -> None:
    content = (
        "Full Name,Work Email,Company,Mobile\n"
        "Grace Hopper,grace@example.com,Navy,(415) 555-0177\n"
        "Grace Again,GRACE@example.com,Navy,\n"
        "Bad Row,not-an-email,,\n"
    )
    files = {"file": ("people.csv", content, "text/csv")}
    preview = await workspace.call("POST", "/import/contacts/preview", files=files)
    assert preview["suggested_map"] == {
        "name": "Full Name",
        "email": "Work Email",
        "phone": "Mobile",
        "account": "Company",
    }
    result = await workspace.call("POST", "/import/contacts", files=files)
    assert (result["created"], result["skipped"], result["failed"]) == (1, 1, 1)
    assert [error["row_number"] for error in result["errors"]] == [3, 4]
    [contact] = await workspace.call("GET", "/contacts")
    assert (contact["first_name"], contact["phone"], contact["consent_email"]) == ("Grace", "+14155550177", False)
    assert [account["name"] for account in await workspace.call("GET", "/accounts")] == ["Navy"]


async def test_export_neutralizes_formulas_and_can_be_imported_again(make_workspace) -> None:
    source, target = await make_workspace(), await make_workspace()
    await source.call("POST", "/accounts", json={"name": '=HYPERLINK("http://x")'}, expect=201)
    exported = (await source.client.get("/api/v1/export/accounts.csv")).text
    assert "'=HYPERLINK" in exported
    await target.call("POST", "/import/accounts", files={"file": ("a.csv", exported, "text/csv")})
    assert (await target.call("GET", "/accounts"))[0]["name"] == '=HYPERLINK("http://x")'


async def test_suggested_slot_can_be_booked_once(workspace) -> None:
    contact = await workspace.add_contact(consent_email=False)
    suggestion = await workspace.call("POST", "/meetings/suggest", json={"contact_id": contact["id"]})
    booking = {"contact_id": contact["id"], "starts_at": suggestion["slots"][0]["starts_at"]}
    meeting = await workspace.call("POST", "/meetings/book", json=booking, expect=201)
    await workspace.call("POST", "/meetings/book", json=booking, expect=409)
    ics = await workspace.client.get(f"/api/v1/meetings/{meeting['id']}/ics")
    assert "BEGIN:VEVENT" in ics.text


async def test_automation_creates_a_task_when_a_meeting_is_completed(workspace) -> None:
    await workspace.call("POST", "/team/sample-data", expect=204)
    [meeting] = await workspace.call("GET", "/meetings")
    await workspace.call("POST", f"/meetings/{meeting['id']}/complete")
    titles = [task["title"] for task in await workspace.call("GET", "/tasks")]
    assert "Send a recap and agree on next steps" in titles


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("How is the pipeline?", "pipeline_summary"),
        ("Which deals are stalled?", "stalled_deals"),
        ("Who are our hot leads?", "hot_leads"),
        ("Draft a follow-up for PeakWorks Renewal", "draft_followup"),
        ("Tell me a story", "help"),
    ],
)
async def test_assistant_works_without_an_ai_provider(workspace, question, intent) -> None:
    await workspace.call("POST", "/team/sample-data", expect=204)
    reply = await workspace.call("POST", "/ai/assistant", json={"message": question})
    assert reply["intent"] == intent
    assert reply["answer"]


async def test_ai_features_explain_when_no_provider_is_configured(workspace) -> None:
    contact = await workspace.add_contact(consent_email=False)
    body = await workspace.call("POST", "/ai/lead-summary", json={"contact_id": contact["id"]}, expect=503)
    assert body["detail"] == "No AI provider is configured."


async def test_health(workspace) -> None:
    assert (await workspace.client.get("/health")).json() == {"status": "ok"}
    assert (await workspace.client.get("/health/ready")).json()["database"] == "connected"
