import json
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import httpx
import psycopg
import pytest
from pydantic import SecretStr

from support_copilot_service.api.routes import get_ticket_service
from support_copilot_service.config import AppSettings
from support_copilot_service.db import get_db_pool
from support_copilot_service.exceptions import TicketNotFoundError
from support_copilot_service.main import create_app
from support_copilot_service.schemas.tickets import TicketResponse


def _settings() -> AppSettings:
    return AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr("test-key"),
        llm_base_url="https://llm.example.com/v1",
        llm_model="test-model",
        embedding_model="test-embedding-model",
        _env_file=None,
    )


@pytest.fixture
def ticket_response() -> TicketResponse:
    return TicketResponse(
        ticket_id="TKT-12345678",
        tenant_id="tenant-1",
        order_id="ORD-4821",
        status="open",
        requested_refund_amount=Decimal("12.34"),
        created_at=datetime(2026, 12, 27, tzinfo=UTC),
    )


@pytest.fixture
def service() -> MagicMock:
    service = MagicMock()
    service.open_ticket = AsyncMock()
    service.get_ticket = AsyncMock()
    return service


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, service: MagicMock):
    monkeypatch.setattr("support_copilot_service.main.setup_logging", MagicMock())
    application = create_app(_settings())
    application.dependency_overrides[get_ticket_service] = lambda: service
    return application


@pytest.mark.asyncio
async def test_health_is_live_without_database(app) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
@pytest.mark.parametrize("database_error", [None, psycopg.OperationalError("database down")])
async def test_readiness_checks_database_pool(app, database_error: Exception | None) -> None:
    connection = MagicMock()
    connection.execute = AsyncMock(side_effect=database_error)
    connection_context = MagicMock()
    connection_context.__aenter__ = AsyncMock(return_value=connection)
    connection_context.__aexit__ = AsyncMock(return_value=None)
    pool = MagicMock()
    pool.connection.return_value = connection_context
    app.dependency_overrides[get_db_pool] = lambda: pool

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health/ready")

    if database_error is None:
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
    else:
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}
    connection.execute.assert_awaited_once_with("SELECT 1")


@pytest.mark.asyncio
async def test_create_ticket_returns_201(
    app, service: MagicMock, ticket_response: TicketResponse
) -> None:
    service.open_ticket.return_value = ticket_response
    payload = {
        "order_id": "ORD-4821",
        "tenant_id": "tenant-1",
        "customer_message": "Please review my refund request",
        "requested_refund_amount": "12.34",
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/tickets", json=payload)

    assert response.status_code == 201
    assert response.json()["ticket_id"] == ticket_response.ticket_id
    service.open_ticket.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_ticket_requires_tenant_header(app, service: MagicMock) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/tickets/TKT-12345678")

    assert response.status_code == 422
    service.get_ticket.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_ticket_passes_tenant_to_service(
    app, service: MagicMock, ticket_response: TicketResponse
) -> None:
    service.get_ticket.return_value = ticket_response

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/tickets/TKT-12345678", headers={"X-Tenant-ID": "tenant-1"}
        )

    assert response.status_code == 200
    assert response.json()["ticket_id"] == ticket_response.ticket_id
    service.get_ticket.assert_awaited_once_with("TKT-12345678", "tenant-1")


@pytest.mark.asyncio
async def test_get_ticket_not_found_uses_exception_handler(
    app, service: MagicMock
) -> None:
    service.get_ticket.side_effect = TicketNotFoundError("Ticket missing")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/tickets/TKT-missing",
            headers={"X-Tenant-ID": "tenant-1", "X-Request-ID": "request-321"},
        )

    assert response.status_code == 404
    assert response.json() == {
        "error": "Ticket missing",
        "request_id": "request-321",
    }


@pytest.mark.asyncio
async def test_stream_demo_emits_sse_events(
    app, monkeypatch: pytest.MonkeyPatch
) -> None:
    sleep = AsyncMock()
    monkeypatch.setattr("support_copilot_service.api.routes.asyncio.sleep", sleep)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/stream/demo")

    events = response.text.strip().split("\n\n")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert [json.loads(event.removeprefix("data: "))["chunk"] for event in events[:-1]] == [
        "Hello",
        "from",
        "the",
        "demo",
    ]
    assert events[-1] == "data: [DONE]"
    assert sleep.await_count == 4
