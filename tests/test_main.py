import json
import logging
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import httpx
import pytest
from psycopg.rows import dict_row
from pydantic import SecretStr

from support_copilot_service.config import AppSettings
from support_copilot_service.db import get_db_pool
from support_copilot_service.logging_config import JsonFormatter
from support_copilot_service.main import create_app


def _settings() -> AppSettings:
    return AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr("test-key"),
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

    pool_factory.assert_called_once_with(
        conninfo=settings.database_url,
        open=False,
        kwargs={"row_factory": dict_row},
    )
    pool.open.assert_awaited_once_with()
    pool.close.assert_awaited_once_with()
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
