import json
from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr

from support_copilot_service.clients.embedding_client import (
    OpenAICompatibleEmbeddingClient,
)
from support_copilot_service.config import AppSettings
from support_copilot_service.exceptions import LLMTimeoutError, LLMUpstreamError


def _settings(max_attempts: int = 2) -> AppSettings:
    return AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr("test-api-key"),
        llm_base_url="https://llm.example.com/v1",
        llm_model="test-chat-model",
        embedding_model="test-embedding-model",
        embedding_dimensions=3,
        llm_max_attempts=max_attempts,
        _env_file=None,
    )


async def _embed(
    handler: Callable[
        [httpx.Request], httpx.Response | Awaitable[httpx.Response]
    ],
    *,
    settings: AppSettings | None = None,
    batch_size: int = 32,
    texts: list[str] | None = None,
) -> list[list[float]]:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=1.0
    ) as http_client:
        client = OpenAICompatibleEmbeddingClient(
            http_client, settings or _settings(), batch_size=batch_size
        )
        return await client.embed_texts(texts or ["one", "two"])


@pytest.mark.asyncio
async def test_embed_texts_batches_and_sorts_response_by_index() -> None:
    requests: list[list[str]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        batch = body["input"]
        requests.append(batch)
        if batch == ["one"]:
            embedding = [0.1, 0.2, 0.3]
        else:
            embedding = [0.2, 0.3, 0.4]
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": embedding}]},
        )

    vectors = await _embed(handler, batch_size=1)

    assert vectors == [[0.1, 0.2, 0.3], [0.2, 0.3, 0.4]]
    assert len(requests) == 2
    assert requests == [["one"], ["two"]]


@pytest.mark.asyncio
async def test_embed_texts_sorts_response_by_index() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.2, 0.3, 0.4]},
                    {"index": 0, "embedding": [0.1, 0.2, 0.3]},
                ]
            },
        )

    vectors = await _embed(handler)

    assert vectors == [[0.1, 0.2, 0.3], [0.2, 0.3, 0.4]]


@pytest.mark.asyncio
async def test_embed_texts_batches_70_inputs_into_32_32_6() -> None:
    batches: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        batches.append(len(body["input"]))
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [0.1, 0.2, 0.3]}
                    for index in range(len(body["input"]))
                ]
            },
        )

    vectors = await _embed(
        handler,
        texts=[f"text-{index}" for index in range(70)],
    )

    assert batches == [32, 32, 6]
    assert len(vectors) == 70


@pytest.mark.asyncio
async def test_embed_query_uses_embedding_endpoint_and_authorization() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://llm.example.com/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer test-api-key"
        assert request.read()
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=1.0
    ) as http_client:
        client = OpenAICompatibleEmbeddingClient(http_client, _settings())
        vector = await client.embed_query("query")

    assert vector == [0.1, 0.2, 0.3]


@pytest.mark.asyncio
async def test_dimension_mismatch_fails_at_client_boundary() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]},
        )

    with pytest.raises(LLMUpstreamError, match="unexpected dimension"):
        await _embed(handler)


@pytest.mark.asyncio
async def test_429_retries_once_then_sorts_vectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(
            200,
            json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]},
        )

    sleep = AsyncMock()
    monkeypatch.setattr(
        "support_copilot_service.clients.embedding_client.asyncio.sleep", sleep
    )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=1.0
    ) as http_client:
        client = OpenAICompatibleEmbeddingClient(http_client, _settings())
        vectors = await client.embed_texts(["one"])

    assert calls == 2
    assert vectors == [[0.1, 0.2, 0.3]]
    sleep.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 401, 404])
async def test_non_retryable_status_fails_immediately(status_code: int) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code)

    with pytest.raises(LLMUpstreamError):
        await _embed(handler)

    assert calls == 1


@pytest.mark.asyncio
async def test_persistent_503_raises_upstream_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    monkeypatch.setattr(
        "support_copilot_service.clients.embedding_client.asyncio.sleep",
        AsyncMock(),
    )

    with pytest.raises(LLMUpstreamError) as exc_info:
        await _embed(handler)

    assert calls == 2
    assert exc_info.value.attempts == 2


@pytest.mark.asyncio
async def test_timeout_raises_timeout_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(
        "support_copilot_service.clients.embedding_client.asyncio.sleep",
        AsyncMock(),
    )

    with pytest.raises(LLMTimeoutError) as exc_info:
        await _embed(handler)

    assert calls == 2
    assert exc_info.value.attempts == 2
