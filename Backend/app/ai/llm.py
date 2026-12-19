"""LLM gateway: provider fallback, daily budget, validated JSON output and tracing."""

from __future__ import annotations

import contextvars
import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from langfuse import Langfuse
from pydantic import BaseModel, SecretStr, ValidationError

from app.core.config import get_settings
from app.events.redis import get_redis_client

logger = logging.getLogger("acufy.ai.llm")

Message = dict[str, str]
Usage = dict[str, Any]

_MAX_OUTPUT_TOKENS = 2048
_BUDGET_TTL_SECONDS = 2 * 24 * 60 * 60
_OPENAI_COMPATIBLE = {
    "groq": ("https://api.groq.com/openai/v1", "groq_api_key"),
    "openai": ("https://api.openai.com/v1", "openai_api_key"),
}
_KEY_SETTINGS = {
    "groq": "groq_api_key",
    "openai": "openai_api_key",
    "anthropic": "anthropic_api_key",
    "gemini": "gemini_api_key",
}


class LLMError(Exception):
    """The model could not produce a usable answer. The message is safe to show to users."""


class LLMBudgetExceededError(LLMError):
    """The team used up its daily allowance."""


class _ProviderError(Exception):
    """One provider attempt failed. Details are for logs only."""


# --- Public API ---------------------------------------------------------------


async def chat(
    messages: list[Message],
    *,
    purpose: str,
    team_id: UUID,
    temperature: float = 0.2,
) -> str:
    """Return the model's reply, trying the fallback provider when the first one fails."""
    chain = _provider_chain()
    if not chain:
        raise LLMError("No AI provider is configured.")
    await _consume_budget(team_id)

    for provider, model in chain:
        started = time.perf_counter()
        with _generation_span(purpose, provider, model, messages) as span:
            try:
                text, usage = await _dispatch(provider, model, messages, temperature)
            except _ProviderError as exc:
                logger.warning("llm failed provider=%s model=%s purpose=%s error=%s", provider, model, purpose, exc)
                _end_span(span, level="ERROR", status_message=str(exc)[:500])
                continue
            latency_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "llm ok provider=%s model=%s purpose=%s team=%s latency_ms=%s usage=%s",
                provider,
                model,
                purpose,
                team_id,
                latency_ms,
                json.dumps(usage),
            )
            _end_span(span, output=text, metadata={"usage": usage, "latency_ms": latency_ms})
            return text

    raise LLMError("The AI provider is unavailable right now. Please try again.")


async def chat_json[SchemaT: BaseModel](
    messages: list[Message],
    schema: type[SchemaT],
    *,
    purpose: str,
    team_id: UUID,
    temperature: float = 0.1,
) -> SchemaT:
    """Return a validated model instance, giving the model one chance to repair bad output."""
    raw = await chat(messages, purpose=purpose, team_id=team_id, temperature=temperature)
    try:
        return parse_model_json(raw, schema)
    except ValueError as first_error:
        logger.info("llm returned invalid JSON purpose=%s error=%s", purpose, first_error)
        repair = [
            *messages,
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": f"That was not valid. Reply with only a JSON object. Problem: {str(first_error)[:400]}",
            },
        ]
        raw = await chat(repair, purpose=f"{purpose}.repair", team_id=team_id, temperature=0)
        try:
            return parse_model_json(raw, schema)
        except ValueError as second_error:
            raise LLMError("The AI returned an unusable answer. Please try again.") from second_error


def parse_model_json[SchemaT: BaseModel](raw: str, schema: type[SchemaT]) -> SchemaT:
    """Extract the first JSON object from model output and validate it. Raises ValueError."""
    start = raw.find("{")
    if start == -1:
        raise ValueError("no JSON object found")
    # strict=False accepts literal newlines inside strings, which models often emit.
    data, _ = json.JSONDecoder(strict=False).raw_decode(raw[start:])
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ValueError(problems) from exc


def get_ai_health() -> dict[str, str]:
    """Report whether a provider is configured, without calling it."""
    chain = _provider_chain()
    settings = get_settings()
    provider, model = chain[0] if chain else (settings.llm_provider.lower(), settings.llm_model)
    return {"status": "ok" if chain else "not_configured", "provider": provider, "model": model}


# --- Budget -------------------------------------------------------------------

_local_usage: dict[str, int] = {}


async def _consume_budget(team_id: UUID) -> None:
    """Count one request against the team's daily limit."""
    limit = get_settings().llm_daily_call_limit
    key = f"acufy:llm-calls:{team_id}:{datetime.now(UTC):%Y%m%d}"
    used: int | None = None

    client = get_redis_client()
    if client is not None:
        try:
            used = int(await client.incr(key))
            if used == 1:
                await client.expire(key, _BUDGET_TTL_SECONDS)
        except Exception as exc:
            logger.warning("LLM budget counter unavailable, counting in this process: %s", exc)

    if used is None:
        if len(_local_usage) > 10_000:
            _local_usage.clear()
        used = _local_usage[key] = _local_usage.get(key, 0) + 1

    if used > limit:
        raise LLMBudgetExceededError("Your team has reached today's AI usage limit. It resets at midnight UTC.")


# --- Providers ----------------------------------------------------------------


def _is_configured(provider: str) -> bool:
    if provider == "ollama":
        return True
    setting = _KEY_SETTINGS.get(provider)
    secret: SecretStr | None = getattr(get_settings(), setting) if setting else None
    return secret is not None and bool(secret.get_secret_value().strip())


def _provider_chain() -> list[tuple[str, str]]:
    settings = get_settings()
    chain = [(settings.llm_provider.lower(), settings.llm_model)]
    if settings.fallback_provider and settings.fallback_model:
        chain.append((settings.fallback_provider.lower(), settings.fallback_model))
    return [(provider, model) for provider, model in chain if _is_configured(provider)]


def _api_key(provider: str) -> str:
    secret: SecretStr = getattr(get_settings(), _KEY_SETTINGS[provider])
    return secret.get_secret_value().strip()


async def _dispatch(provider: str, model: str, messages: list[Message], temperature: float) -> tuple[str, Usage]:
    try:
        if provider in _OPENAI_COMPATIBLE:
            text, usage = await _call_openai_compatible(provider, model, messages, temperature)
        elif provider == "anthropic":
            text, usage = await _call_anthropic(model, messages)
        elif provider == "gemini":
            text, usage = await _call_gemini(model, messages, temperature)
        elif provider == "ollama":
            text, usage = await _call_ollama(model, messages, temperature)
        else:
            raise _ProviderError(f"unsupported provider {provider}")
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        raise _ProviderError(f"unexpected response shape: {exc!r}") from exc
    if not text.strip():
        raise _ProviderError("empty response")
    return text.strip(), usage


async def _post(url: str, *, payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise _ProviderError(f"request failed: {exc!r}") from exc
    if response.is_error:
        raise _ProviderError(f"HTTP {response.status_code}: {response.text[:500]}")
    return response.json()


def _split_system(messages: list[Message]) -> tuple[str, list[Message]]:
    system = "\n".join(message["content"] for message in messages if message["role"] == "system")
    return system, [message for message in messages if message["role"] != "system"]


async def _call_openai_compatible(
    provider: str, model: str, messages: list[Message], temperature: float
) -> tuple[str, Usage]:
    base_url, _ = _OPENAI_COMPATIBLE[provider]
    data = await _post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {_api_key(provider)}"},
        payload={"model": model, "messages": messages, "temperature": temperature},
    )
    return data["choices"][0]["message"]["content"] or "", data.get("usage") or {}


async def _call_anthropic(model: str, messages: list[Message]) -> tuple[str, Usage]:
    system, turns = _split_system(messages)
    payload: dict[str, Any] = {"model": model, "messages": turns, "max_tokens": _MAX_OUTPUT_TOKENS}
    if system:
        payload["system"] = system
    data = await _post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": _api_key("anthropic"), "anthropic-version": "2023-06-01"},
        payload=payload,
    )
    text = "".join(block["text"] for block in data["content"] if block["type"] == "text")
    return text, data.get("usage") or {}


async def _call_gemini(model: str, messages: list[Message], temperature: float) -> tuple[str, Usage]:
    system, turns = _split_system(messages)
    payload: dict[str, Any] = {
        "contents": [
            {"role": "model" if turn["role"] == "assistant" else "user", "parts": [{"text": turn["content"]}]}
            for turn in turns
        ],
        "generationConfig": {"temperature": temperature},
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    data = await _post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": _api_key("gemini")},
        payload=payload,
    )
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(part.get("text", "") for part in parts), data.get("usageMetadata") or {}


async def _call_ollama(model: str, messages: list[Message], temperature: float) -> tuple[str, Usage]:
    data = await _post(
        f"{get_settings().ollama_base_url.rstrip('/')}/api/chat",
        payload={"model": model, "messages": messages, "stream": False, "options": {"temperature": temperature}},
    )
    usage = {"prompt_tokens": data.get("prompt_eval_count"), "completion_tokens": data.get("eval_count")}
    return data["message"]["content"], usage


# --- Tracing (Langfuse, optional) ---------------------------------------------
# Tracing must never break a request, so every Langfuse call is guarded.

_current_trace: contextvars.ContextVar[Any] = contextvars.ContextVar("acufy_langfuse_trace", default=None)
_langfuse: Langfuse | None = None
_langfuse_ready = False


def _langfuse_client() -> Langfuse | None:
    global _langfuse, _langfuse_ready
    if not _langfuse_ready:
        _langfuse_ready = True
        settings = get_settings()
        if settings.langfuse_public_key and settings.langfuse_secret_key and settings.langfuse_base_url:
            try:
                _langfuse = Langfuse(
                    public_key=settings.langfuse_public_key.get_secret_value(),
                    secret_key=settings.langfuse_secret_key.get_secret_value(),
                    host=settings.langfuse_base_url,
                )
            except Exception:
                logger.warning("Langfuse tracing is disabled: the client could not start", exc_info=True)
    return _langfuse


@contextmanager
def trace(name: str, *, team_id: UUID, metadata: dict[str, Any] | None = None) -> Iterator[None]:
    """Group the LLM calls made inside the block under one trace."""
    client = _langfuse_client()
    root = None
    if client is not None:
        try:
            root = client.trace(name=name, session_id=str(team_id), metadata=metadata or {})
        except Exception:
            logger.debug("Langfuse trace failed", exc_info=True)
    token = _current_trace.set(root)
    try:
        yield
    finally:
        _current_trace.reset(token)


@contextmanager
def _generation_span(purpose: str, provider: str, model: str, messages: list[Message]) -> Iterator[Any]:
    parent = _current_trace.get() or _langfuse_client()
    span = None
    if parent is not None:
        try:
            span = parent.generation(name=purpose, model=model, input=messages, metadata={"provider": provider})
        except Exception:
            logger.debug("Langfuse generation failed", exc_info=True)
    yield span


def _end_span(span: Any, **fields: Any) -> None:
    if span is None:
        return
    try:
        span.end(**fields)
    except Exception:
        logger.debug("Langfuse span end failed", exc_info=True)


def flush_traces() -> None:
    """Send buffered traces. Blocking, so call it only at shutdown."""
    if _langfuse is not None:
        try:
            _langfuse.flush()
        except Exception:
            logger.debug("Langfuse flush failed", exc_info=True)
