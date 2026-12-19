"""The model gateway against a fake provider: request formats, fallback, repair and limits."""

import functools
import json
from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.ai import llm
from app.ai.llm import LLMError, chat, chat_json
from app.core.config import get_settings
from app.schemas.ai import LeadSummaryResponse

PROMPT = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hello"}]
Reply = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[httpx.Request]]:
    """Answer every outgoing request with `reply` and return the list of requests."""
    real_client = httpx.AsyncClient

    def install(reply: Reply, **settings: object) -> list[httpx.Request]:
        requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return reply(request)

        options = {"llm_provider": "groq", "llm_model": "test", "groq_api_key": SecretStr("key"), **settings}
        for name, value in options.items():
            monkeypatch.setattr(get_settings(), name, value)
        transport = httpx.MockTransport(handle)
        monkeypatch.setattr(httpx, "AsyncClient", functools.partial(real_client, transport=transport))
        return requests

    return install


def _openai(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.mark.parametrize(
    ("name", "host", "answer"),
    [
        ("groq", "api.groq.com", {"choices": [{"message": {"content": "Hi"}}]}),
        ("openai", "api.openai.com", {"choices": [{"message": {"content": "Hi"}}]}),
        ("anthropic", "api.anthropic.com", {"content": [{"type": "text", "text": "Hi"}]}),
        ("gemini", "generativelanguage.googleapis.com", {"candidates": [{"content": {"parts": [{"text": "Hi"}]}}]}),
        ("ollama", "127.0.0.1", {"message": {"content": "Hi"}}),
    ],
)
async def test_every_provider_format(provider, name, host, answer) -> None:
    settings = {} if name == "ollama" else {f"{name}_api_key": SecretStr("key")}
    requests = provider(lambda _: httpx.Response(200, json=answer), llm_provider=name, **settings)
    assert await chat(PROMPT, purpose="test", team_id=uuid4()) == "Hi"
    assert requests[0].url.host == host
    assert "Be brief." in requests[0].content.decode()


async def test_fallback_provider_takes_over(provider) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if "groq" in request.url.host else _openai("From the fallback")

    provider(reply, fallback_provider="openai", fallback_model="test", openai_api_key=SecretStr("key"))
    assert await chat(PROMPT, purpose="test", team_id=uuid4()) == "From the fallback"


async def test_all_providers_failing_is_a_clear_error(provider) -> None:
    provider(lambda _: httpx.Response(429))
    with pytest.raises(LLMError, match="unavailable"):
        await chat(PROMPT, purpose="test", team_id=uuid4())


async def test_bad_json_is_repaired_once(provider) -> None:
    good = json.dumps({"summary": "S", "recommended_next_action": "Call", "priority": "high"})
    answers = iter(["not json", good])
    requests = provider(lambda _: _openai(next(answers)))
    result = await chat_json(PROMPT, LeadSummaryResponse, purpose="test", team_id=uuid4())
    assert result.summary == "S"
    assert len(requests) == 2


async def test_daily_limit_is_per_team(provider, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "_local_usage", {})
    provider(lambda _: _openai("Hi"), llm_daily_call_limit=1)
    team_id = uuid4()
    await chat(PROMPT, purpose="test", team_id=team_id)
    with pytest.raises(LLMError, match="limit"):
        await chat(PROMPT, purpose="test", team_id=team_id)
    await chat(PROMPT, purpose="test", team_id=uuid4())


async def test_model_text_reaches_the_approval_queue_but_prices_come_from_the_crm(workspace, provider) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        prompt = request.content.decode()
        if "next_steps" in prompt:
            return _openai(json.dumps({"overview": "Model overview.", "next_steps": ["Sign", "Start"]}))
        if "subject" in prompt:
            return _openai(json.dumps({"subject": "Model subject", "body": "Hi Ada, could we talk this week?"}))
        return _openai(json.dumps({"research_summary": "R", "outreach_angle": "A", "confidence_score": 40}))

    provider(reply)
    contact = await workspace.add_contact()
    [approval] = await workspace.call("GET", "/approvals")
    assert approval["subject"] == "Model subject"

    deal = await workspace.call(
        "POST",
        "/deals",
        json={"name": "Pilot", "amount": "750", "stage_id": str(workspace.stages["Lead"]), "contact_id": contact["id"]},
        expect=201,
    )
    proposal = await workspace.call("POST", f"/deals/{deal['id']}/proposals", expect=201)
    assert "Model overview." in proposal["content"]
    assert "750.00 USD" in proposal["content"]
