import json
import logging
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from support_copilot_service.api.routes import get_triage_service
from support_copilot_service.config import AppSettings
from support_copilot_service.logging_config import JsonFormatter
from support_copilot_service.main import create_app
from support_copilot_service.schemas.llm import LLMCallResult
from support_copilot_service.services.triage_service import TriageService

_API_KEY = "test-only-sensitive-api-key"


def _app_with_fake_llm(
    monkeypatch: pytest.MonkeyPatch, content: str
) -> tuple[FastAPI, MagicMock]:
    monkeypatch.setattr("support_copilot_service.main.setup_logging", MagicMock())
    settings = AppSettings(
        database_url="postgresql://user:password@localhost:5432/support_copilot",
        llm_api_key=SecretStr(_API_KEY),
        llm_base_url="https://llm.example.com/v1",
        llm_model="test-model",
        embedding_model="test-embedding-model",
        _env_file=None,
    )
    app = create_app(settings)
    fake_client = MagicMock()
    fake_client.complete_json = AsyncMock(
        return_value=LLMCallResult(
            content=content,
            model="provider-model",
            prompt_tokens=11,
            completion_tokens=7,
            total_tokens=18,
            latency_ms=37.5,
            attempts=2,
        )
    )
    app.dependency_overrides[get_triage_service] = lambda: TriageService(
        fake_client, settings.llm_model
    )
    return app, fake_client


@pytest.mark.asyncio
async def test_classify_endpoint_returns_valid_classification_and_safe_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    app, fake_client = _app_with_fake_llm(
        monkeypatch,
        '{"category":"damaged_item","urgency":"high",'
        '"needs_human_review":true,"confidence":0.9,'
        '"rationale":"Customer reports a broken item."}',
    )
    caplog.set_level(
        logging.INFO, logger="support_copilot_service.services.triage_service"
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/classify",
            json={
                "tenant_id": "tenant-1",
                "customer_message": "The parcel is broken.",
            },
        )

    assert response.status_code == 200
    assert response.json()["classification"]["category"] == "damaged_item"
    assert response.json()["fallback_used"] is False
    fake_client.complete_json.assert_awaited_once()
    records = [
        record
        for record in caplog.records
        if record.name == "support_copilot_service.services.triage_service"
    ]
    assert len(records) == 1
    payload = json.loads(JsonFormatter().format(records[0]))
    assert payload["prompt_tokens"] == 11
    assert payload["completion_tokens"] == 7
    assert payload["latency_ms"] == 37.5
    assert payload["attempts"] == 2
    assert _API_KEY not in json.dumps(payload)


@pytest.mark.parametrize(
    "content",
    [
        '{"category":',
        (
            '{"category":"damaged_item","urgency":"high",'
            '"needs_human_review":true,"confidence":0.9,'
            '"rationale":"Looks broken.","unexpected":"field"}'
        ),
    ],
)
@pytest.mark.asyncio
async def test_classify_endpoint_uses_safe_fallback_for_invalid_json(
    monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    app, _ = _app_with_fake_llm(monkeypatch, content)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/classify",
            json={
                "tenant_id": "tenant-1",
                "customer_message": "The parcel is broken.",
            },
        )

    assert response.status_code == 200
    assert response.json()["classification"]["needs_human_review"] is True
    assert response.json()["fallback_used"] is True


@pytest.mark.asyncio
async def test_extract_endpoint_normalizes_order_and_accepts_null_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, fake_client = _app_with_fake_llm(
        monkeypatch,
        '{"order_id":" ord-4821 ","requested_refund_amount":null,'
        '"currency":null,"reason":"Damaged item",'
        '"missing_fields":["requested_refund_amount"]}',
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/extract",
            json={
                "tenant_id": "tenant-1",
                "customer_message": "Order damaged on arrival.",
            },
        )

    assert response.status_code == 200
    assert response.json()["extraction"]["order_id"] == "ORD-4821"
    assert response.json()["extraction"]["requested_refund_amount"] is None
    assert response.json()["extraction"]["currency"] is None
    fake_client.complete_json.assert_awaited_once()
