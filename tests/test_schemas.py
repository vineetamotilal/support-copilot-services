from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError

from support_copilot_service.schemas.llm import (
    LLMCallResult,
    TicketClassification,
    TicketExtraction,
)
from support_copilot_service.schemas.orders import Order
from support_copilot_service.schemas.retrieval import DocumentChunk, SearchResult
from support_copilot_service.schemas.tickets import (
    CreateTicketRequest,
    TicketResponse,
)


def test_document_chunk_and_search_result_are_frozen() -> None:
    chunk = DocumentChunk(
        chunk_id="chunk-1",
        doc_id="doc-1",
        tenant_id="tenant-1",
        source_path="policies/return.md",
        section_heading="Return Window",
        content="Returns are accepted within 14 days.",
        content_hash="hash-1",
        metadata={"language": "en"},
    )
    result = SearchResult(
        chunk_id=chunk.chunk_id,
        doc_id=chunk.doc_id,
        tenant_id=chunk.tenant_id,
        source_path=chunk.source_path,
        section_heading=chunk.section_heading,
        content=chunk.content,
        cosine_distance=0.15,
        vector_rank=1,
        lexical_rank=2,
        rrf_score=0.032,
        match_source="both",
    )

    assert result.chunk_id == chunk.chunk_id
    with pytest.raises(ValidationError):
        chunk.content = "changed"
    with pytest.raises(ValidationError):
        result.match_source = "other"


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
        ("ord-4821", "ORD-4821"),
        ("  ord-4821  ", "ORD-4821"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_ticket_extraction_normalizes_order_id(
    order_id: str | None, expected: str | None
) -> None:
    extraction = TicketExtraction(order_id=order_id)

    assert extraction.order_id == expected


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("499.50", Decimal("499.50")),
        (499.5, Decimal("499.5")),
    ],
)
def test_ticket_extraction_accepts_decimal_amounts(
    amount: str | float, expected: Decimal
) -> None:
    extraction = TicketExtraction(requested_refund_amount=amount)

    assert extraction.requested_refund_amount == expected


def test_ticket_extraction_rejects_float_precision_noise() -> None:
    with pytest.raises(ValidationError):
        TicketExtraction(requested_refund_amount=499.5000000001)


@pytest.mark.parametrize(
    "data",
    [
        {"order_id": "BAD-1"},
        {"requested_refund_amount": Decimal("0.00")},
        {"currency": "CAD"},
        {"reason": "x" * 501},
        {"unexpected": "value"},
    ],
)
def test_ticket_extraction_rejects_invalid_values(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TicketExtraction.model_validate(data)


def test_ticket_extraction_defaults_missing_fields_and_is_frozen() -> None:
    extraction = TicketExtraction()

    assert extraction.missing_fields == ()
    with pytest.raises(ValidationError):
        extraction.order_id = "ORD-4821"


def test_llm_call_result_is_frozen() -> None:
    result = LLMCallResult(
        content="response",
        model="test-model",
        prompt_tokens=10,
        completion_tokens=5,
        total_tokens=15,
        latency_ms=123.4,
        attempts=1,
    )

    with pytest.raises(ValidationError):
        result.attempts = 2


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
