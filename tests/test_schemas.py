from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError

from support_copilot_service.schemas.llm import TicketClassification
from support_copilot_service.schemas.orders import Order
from support_copilot_service.schemas.tickets import (
    CreateTicketRequest,
    TicketResponse,
)


def test_ticket_classification_validates_and_is_frozen() -> None:
    classification = TicketClassification(
        category="damaged_item",
        urgency="high",
        needs_human_review=True,
        confidence=0.9,
        rationale="The customer reports a damaged item.",
    )

    assert classification.category == "damaged_item"
    with pytest.raises(ValidationError):
        classification.urgency = "low"


@pytest.mark.parametrize(
    "data",
    [
        {
            "category": "unknown",
            "urgency": "high",
            "needs_human_review": True,
            "confidence": 0.9,
            "rationale": "Valid rationale.",
        },
        {
            "category": "other",
            "urgency": "urgent",
            "needs_human_review": False,
            "confidence": 0.9,
            "rationale": "Valid rationale.",
        },
        {
            "category": "other",
            "urgency": "low",
            "needs_human_review": False,
            "confidence": 1.1,
            "rationale": "Valid rationale.",
        },
        {
            "category": "other",
            "urgency": "low",
            "needs_human_review": False,
            "confidence": 0.5,
            "rationale": "Nope",
            "unexpected": True,
        },
    ],
)
def test_ticket_classification_rejects_invalid_values(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TicketClassification.model_validate(data)


@pytest.mark.parametrize("rationale", ["tiny", "x" * 301])
def test_ticket_classification_validates_rationale_length(rationale: str) -> None:
    with pytest.raises(ValidationError):
        TicketClassification(
            category="other",
            urgency="low",
            needs_human_review=False,
            confidence=0.5,
            rationale=rationale,
        )


@pytest.mark.parametrize(
    ("order_id", "expected"),
    [
        ("  ord-4821 ", "ORD-4821"),
    ],
)
def test_create_ticket_request_normalizes_order_id(
    order_id: str, expected: str
) -> None:
    request = CreateTicketRequest(
        order_id=order_id,
        tenant_id="tenant-1",
        customer_message="Please review my refund request",
    )

    assert request.order_id == expected


@pytest.mark.parametrize("order_id", ["BAD-1", 123])
def test_create_ticket_request_rejects_invalid_order_id(order_id: object) -> None:
    with pytest.raises(ValidationError):
        CreateTicketRequest(
            order_id=order_id,
            tenant_id="tenant-1",
            customer_message="Please review my refund request",
        )


def test_create_ticket_request_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        CreateTicketRequest(
            order_id="ORD-4821",
            tenant_id="tenant-1",
            customer_message="Please review my refund request",
            unexpected="value",
        )


@pytest.mark.parametrize("amount", [Decimal(0), Decimal("-1.00")])
def test_create_ticket_request_rejects_non_positive_refunds(
    amount: Decimal,
) -> None:
    with pytest.raises(ValidationError):
        CreateTicketRequest(
            order_id="ORD-4821",
            tenant_id="tenant-1",
            customer_message="Please review my refund request",
            requested_refund_amount=amount,
        )


def test_delivered_order_requires_delivery_timestamp() -> None:
    with pytest.raises(ValidationError):
        Order(
            order_id="ORD-4821",
            tenant_id="tenant-1",
            customer_id="customer-1",
            amount=Decimal("499.50"),
            currency="INR",
            status="delivered",
            delivered_at=None,
        )


def test_ticket_response_excludes_internal_notes() -> None:
    response = TicketResponse(
        ticket_id="TKT-1234ABCD",
        tenant_id="tenant-1",
        order_id="ORD-4821",
        status="open",
        requested_refund_amount=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    assert "internal_notes" not in response.model_dump()


def test_order_list_type_adapter_validates_raw_dicts() -> None:
    orders = TypeAdapter(list[Order]).validate_python(
        [
            {
                "order_id": "ORD-4821",
                "tenant_id": "tenant-1",
                "customer_id": "customer-1",
                "amount": "499.50",
                "currency": "INR",
                "status": "shipped",
            },
            {
                "order_id": "ORD-4822",
                "tenant_id": "tenant-2",
                "customer_id": "customer-2",
                "amount": Decimal("12.00"),
                "currency": "USD",
                "status": "delivered",
                "delivered_at": "2026-01-01T00:00:00Z",
            },
        ]
    )

    assert len(orders) == 2
    assert orders[0].amount == Decimal("499.50")
    assert orders[1].delivered_at == datetime(2026, 1, 1, tzinfo=UTC)
