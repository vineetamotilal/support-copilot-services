import json
import logging
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import httpx
import pytest
from psycopg.rows import dict_row
from pydantic import SecretStr

from support_copilot_service.clients.embedding_client import (
    OpenAICompatibleEmbeddingClient,
)
from support_copilot_service.clients.llm_client import OpenAICompatibleLLMClient
from support_copilot_service.config import AppSettings
from support_copilot_service.db import get_db_pool
from support_copilot_service.exceptions import (
    InvalidRefundRequestError,
    LLMRateLimitError,
    LLMSchemaValidationError,
    LLMServiceError,
    LLMTimeoutError,
    LLMUpstreamError,
    OrderNotFoundError,
    SupportCopilotError,
    TicketNotFoundError,
)
from support_copilot_service.logging_config import JsonFormatter
from support_copilot_service.main import create_app


def _settings() -> AppSettings:
    return AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr("test-key"),
        llm_base_url="https://llm.example.com/v1",
        llm_model="test-model",
        embedding_model="test-embedding-model",
        _env_file=None,
    )


@pytest.mark.asyncio
async def test_lifespan_opens_and_closes_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = MagicMock()
    pool.open = AsyncMock()
    pool.close = AsyncMock()
    pool_factory = MagicMock(return_value=pool)
    setup_logging = MagicMock()
    monkeypatch.setattr("support_copilot_service.main.AsyncConnectionPool", pool_factory)
    monkeypatch.setattr("support_copilot_service.main.setup_logging", setup_logging)
    settings = _settings()
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        assert get_db_pool(MagicMock(app=app)) is pool
        http_client = app.state.llm_http_client
        assert isinstance(app.state.llm_client, OpenAICompatibleLLMClient)
        assert app.state.llm_client._http_client is http_client
        assert isinstance(app.state.embedding_client, OpenAICompatibleEmbeddingClient)
        assert app.state.embedding_client._http_client is http_client
        assert http_client.timeout.read == settings.llm_timeout_seconds

    pool_factory.assert_called_once_with(
        conninfo=settings.database_url,
        open=False,
        kwargs={"row_factory": dict_row},
    )
    pool.open.assert_awaited_once_with()
    pool.close.assert_awaited_once_with()
    assert http_client.is_closed
    setup_logging.assert_called_once_with(settings.log_level)


@pytest.mark.asyncio
async def test_request_middleware_echoes_id_and_logs_structured_fields(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(
        "support_copilot_service.main.setup_logging", MagicMock()
    )
    app = create_app(_settings())
    caplog.set_level(logging.INFO, logger="support_copilot_service.main")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/missing", headers={"X-Request-ID": "request-123"})

    assert response.status_code == 404
    assert response.headers["X-Request-ID"] == "request-123"
    records = [
        record
        for record in caplog.records
        if record.name == "support_copilot_service.main"
    ]
    assert len(records) == 1

    payload = json.loads(JsonFormatter().format(records[0]))
    assert payload["method"] == "GET"
    assert payload["path"] == "/missing"
    assert payload["status"] == 404
    assert payload["request_id"] == "request-123"
    assert isinstance(payload["duration_ms"], (int, float))


@pytest.mark.asyncio
async def test_request_middleware_generates_id_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "support_copilot_service.main.setup_logging", MagicMock()
    )
    app = create_app(_settings())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/missing")

    UUID(response.headers["X-Request-ID"])


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (TicketNotFoundError("Ticket missing"), 404),
        (OrderNotFoundError("Order missing"), 404),
        (InvalidRefundRequestError("Invalid refund"), 400),
        (SupportCopilotError("Domain failure"), 400),
    ],
)
@pytest.mark.asyncio
async def test_domain_exception_handlers_include_request_id(
    monkeypatch: pytest.MonkeyPatch, error: Exception, status_code: int
) -> None:
    monkeypatch.setattr("support_copilot_service.main.setup_logging", MagicMock())
    app = create_app(_settings())

    @app.get("/raise")
    async def raise_domain_error() -> None:
        raise error

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/raise", headers={"X-Request-ID": "request-456"})

    assert response.status_code == status_code
    assert response.json() == {
        "error": str(error),
        "request_id": "request-456",
    }
    assert response.headers["X-Request-ID"] == "request-456"


@pytest.mark.parametrize(
    ("error", "status_code", "safe_message"),
    [
        (
            LLMRateLimitError("Authorization: Bearer sensitive-key"),
            429,
            "LLM provider rate limit exceeded",
        ),
        (
            LLMTimeoutError("provider response included sensitive details"),
            504,
            "LLM provider timed out",
        ),
        (LLMUpstreamError("raw provider error"), 502, "LLM provider error"),
        (
            LLMSchemaValidationError("raw invalid response"),
            502,
            "LLM provider returned an invalid response",
        ),
        (LLMServiceError("raw service error"), 502, "LLM service error"),
    ],
)
@pytest.mark.asyncio
async def test_llm_exception_handlers_return_safe_responses(
    monkeypatch: pytest.MonkeyPatch,
    error: LLMServiceError,
    status_code: int,
    safe_message: str,
) -> None:
    monkeypatch.setattr("support_copilot_service.main.setup_logging", MagicMock())
    app = create_app(_settings())

    @app.get("/raise")
    async def raise_llm_error() -> None:
        raise error

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/raise", headers={"X-Request-ID": "llm-request"})

    assert response.status_code == status_code
    assert response.json() == {
        "error": safe_message,
        "request_id": "llm-request",
    }
    assert "sensitive" not in response.text
    assert "raw " not in response.text
    assert "Authorization" not in response.text


@pytest.mark.asyncio
async def test_unhandled_exception_returns_generic_response_and_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("support_copilot_service.main.setup_logging", MagicMock())
    app = create_app(_settings())

    @app.get("/raise")
    async def raise_unhandled_error() -> None:
        raise RuntimeError("sensitive SQL failure details")

    caplog.set_level(logging.ERROR, logger="support_copilot_service.main")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/raise", headers={"X-Request-ID": "request-789"})

    assert response.status_code == 500
    assert response.json() == {
        "error": "Internal server error",
        "request_id": "request-789",
    }
    assert response.headers["X-Request-ID"] == "request-789"
    error_records = [
        record
        for record in caplog.records
        if record.name == "support_copilot_service.main"
        and record.message == "unhandled_exception"
    ]
    assert len(error_records) == 1
    assert error_records[0].exc_info is not None
