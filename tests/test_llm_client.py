import json
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import BaseModel, SecretStr

from support_copilot_service.clients.llm_client import OpenAICompatibleLLMClient
from support_copilot_service.config import AppSettings
from support_copilot_service.exceptions import (
    LLMRateLimitError,
    LLMSchemaValidationError,
    LLMTimeoutError,
    LLMUpstreamError,
)
from support_copilot_service.schemas.llm import LLMCallResult


class ExampleResponse(BaseModel):
    answer: str


def _settings(max_attempts: int = 2) -> AppSettings:
    return AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr("test-api-key"),
        llm_base_url="https://llm.example.com/v1",
        llm_model="test-model",
        llm_max_attempts=max_attempts,
        embedding_model="test-embedding-model",
        _env_file=None,
    )


def _success_response(
    *,
    usage: dict[str, int] | None = None,
) -> httpx.Response:
    body: dict[str, object] = {
        "model": "provider-model",
        "choices": [{"message": {"content": '{"answer":"resolved"}'}}],
    }
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


async def _complete(
    handler: Callable[
        [httpx.Request], httpx.Response | Awaitable[httpx.Response]
    ],
    *,
    settings: AppSettings | None = None,
) -> LLMCallResult:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=1.0
    ) as http_client:
        llm_client = OpenAICompatibleLLMClient(http_client, settings or _settings())
        return await llm_client.complete_json(
            system_prompt="Classify the request.",
            user_prompt="Need help.",
            response_model=ExampleResponse,
        )


@pytest.mark.asyncio
async def test_success_sends_json_schema_prompt_and_returns_usage() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://llm.example.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-api-key"
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["response_format"] == {"type": "json_object"}
        assert "JSON Schema" in body["messages"][0]["content"]
        assert '"properties"' in body["messages"][0]["content"]
        return _success_response(
            usage={
                "prompt_tokens": 12,
                "completion_tokens": 7,
                "total_tokens": 19,
            }
        )

    result = await _complete(handler)

    assert result.content == '{"answer":"resolved"}'
    assert result.model == "provider-model"
    assert result.prompt_tokens == 12
    assert result.completion_tokens == 7
    assert result.total_tokens == 19
    assert result.attempts == 1
    assert result.latency_ms >= 0


@pytest.mark.asyncio
async def test_missing_usage_defaults_token_counts_to_zero() -> None:
    result = await _complete(lambda request: _success_response())

    assert result.prompt_tokens == 0
    assert result.completion_tokens == 0
    assert result.total_tokens == 0


@pytest.mark.asyncio
async def test_timeout_retries_and_reports_attempt_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("temporary timeout")
        return _success_response()

    sleep = AsyncMock()
    monkeypatch.setattr("support_copilot_service.clients.llm_client.asyncio.sleep", sleep)

    result = await _complete(handler)

    assert calls == 2
    assert result.attempts == 2
    sleep.assert_awaited_once()


@pytest.mark.asyncio
async def test_exhausted_timeout_raises_timeout_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("temporary timeout")

    sleep = AsyncMock()
    monkeypatch.setattr("support_copilot_service.clients.llm_client.asyncio.sleep", sleep)

    with pytest.raises(LLMTimeoutError) as exc_info:
        await _complete(handler, settings=_settings(max_attempts=3))

    assert calls == 3
    assert exc_info.value.attempts == 3
    assert sleep.await_count == 2


@pytest.mark.asyncio
async def test_rate_limit_retries_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "2.5"})
        return _success_response()

    backoff = MagicMock(return_value=0.0)
    sleep = AsyncMock()
    monkeypatch.setattr(
        "support_copilot_service.clients.llm_client.compute_backoff_seconds", backoff
    )
    monkeypatch.setattr("support_copilot_service.clients.llm_client.asyncio.sleep", sleep)

    result = await _complete(handler)

    assert result.attempts == 2
    backoff.assert_called_once_with(0, retry_after="2.5")
    sleep.assert_awaited_once_with(0.0)


@pytest.mark.asyncio
async def test_exhausted_rate_limit_raises_rate_limit_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    with pytest.raises(LLMRateLimitError):
        await _complete(handler, settings=_settings(max_attempts=1))


@pytest.mark.asyncio
async def test_server_error_retries() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503)
        return _success_response()

    result = await _complete(handler)

    assert calls == 2
    assert result.attempts == 2


@pytest.mark.asyncio
async def test_exhausted_server_error_raises_upstream_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    sleep = AsyncMock()
    monkeypatch.setattr("support_copilot_service.clients.llm_client.asyncio.sleep", sleep)

    with pytest.raises(LLMUpstreamError) as exc_info:
        await _complete(handler, settings=_settings(max_attempts=3))

    assert calls == 3
    assert exc_info.value.attempts == 3
    assert sleep.await_count == 2


@pytest.mark.asyncio
async def test_connect_error_retries() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("connection refused")
        return _success_response()

    result = await _complete(handler)

    assert calls == 2
    assert result.attempts == 2


@pytest.mark.parametrize("status_code", [400, 401, 403, 404])
@pytest.mark.asyncio
async def test_client_errors_fail_without_retry(status_code: int) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, text="provider response")

    with pytest.raises(LLMUpstreamError) as exc_info:
        await _complete(handler)

    assert calls == 1
    assert exc_info.value.attempts == 1


@pytest.mark.asyncio
async def test_invalid_structured_content_raises_schema_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"unexpected":true}'}}]},
        )

    with pytest.raises(LLMSchemaValidationError):
        await _complete(handler)
