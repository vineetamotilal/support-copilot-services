import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import SecretStr

from support_copilot_service.api.routes import get_ticket_repository
from support_copilot_service.config import AppSettings
from support_copilot_service.main import create_app
from support_copilot_service.repositories.ticket_repo import InMemoryTicketRepository


def _app_with_memory_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[httpx.ASGITransport, InMemoryTicketRepository]:
    monkeypatch.setattr("support_copilot_service.main.setup_logging", MagicMock())
    app_settings = AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr("test-key"),
        llm_base_url="https://llm.example.com/v1",
        llm_model="test-model",
        _env_file=None,
    )
    app = create_app(app_settings)
    repository = InMemoryTicketRepository()
    app.dependency_overrides[get_ticket_repository] = lambda: repository
    return httpx.ASGITransport(app=app), repository


@pytest.mark.asyncio
async def test_create_ticket_returns_response_without_internal_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, _ = _app_with_memory_repository(monkeypatch)

    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.post(
            "/tickets",
            headers={"X-Request-ID": "request-create-1"},
            json={
                "order_id": "ORD-4821",
                "tenant_id": "tenant-1",
                "customer_message": "Please review my refund request",
                "requested_refund_amount": "12.34",
            },
        )

    assert response.status_code == 201
    assert response.headers["X-Request-ID"] == "request-create-1"
    assert "internal_notes" not in response.json()
    assert response.json()["tenant_id"] == "tenant-1"


@pytest.mark.asyncio
async def test_create_ticket_rejects_unexpected_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, repository = _app_with_memory_repository(monkeypatch)

    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.post(
            "/tickets",
            json={
                "order_id": "ORD-4821",
                "tenant_id": "tenant-1",
                "customer_message": "Please review my refund request",
                "internal_notes": ["unexpected"],
            },
        )

    assert response.status_code == 422
    assert await repository.list_by_tenant("tenant-1") == []


@pytest.mark.asyncio
async def test_get_ticket_enforces_tenant_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, _ = _app_with_memory_repository(monkeypatch)

    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        created = await client.post(
            "/tickets",
            json={
                "order_id": "ORD-4821",
                "tenant_id": "tenant-1",
                "customer_message": "Please review my refund request",
                "requested_refund_amount": "12.34",
            },
        )
        ticket_id = created.json()["ticket_id"]

        matching_tenant = await client.get(
            f"/tickets/{ticket_id}", headers={"X-Tenant-ID": "tenant-1"}
        )
        wrong_tenant = await client.get(
            f"/tickets/{ticket_id}", headers={"X-Tenant-ID": "tenant-2"}
        )

    assert created.status_code == 201
    assert matching_tenant.status_code == 200
    assert matching_tenant.json()["ticket_id"] == ticket_id
    assert wrong_tenant.status_code == 404
    assert wrong_tenant.json()["error"] == f"Ticket {ticket_id} not found"


@pytest.mark.asyncio
async def test_demo_stream_contains_all_chunks_and_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, _ = _app_with_memory_repository(monkeypatch)
    monkeypatch.setattr(
        "support_copilot_service.api.routes.asyncio.sleep", AsyncMock()
    )

    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.get("/stream/demo")

    events = response.text.strip().split("\n\n")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert [
        json.loads(event.removeprefix("data: "))["chunk"] for event in events[:-1]
    ] == ["Hello", "from", "the", "demo"]
    assert events[-1] == "data: [DONE]"
