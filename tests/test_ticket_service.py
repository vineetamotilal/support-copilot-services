import json
import logging
from decimal import Decimal

import pytest

from support_copilot_service.exceptions import TicketNotFoundError
from support_copilot_service.logging_config import JsonFormatter
from support_copilot_service.repositories.ticket_repo import InMemoryTicketRepository
from support_copilot_service.schemas.tickets import CreateTicketRequest
from support_copilot_service.services.ticket_service import TicketService


@pytest.mark.parametrize(
    ("amount", "expected_status"),
    [
        (Decimal("100.00"), "open"),
        (Decimal("50.00"), "open"),
        (Decimal("100.01"), "needs_approval"),
    ],
)
async def test_open_ticket_routes_refund_by_threshold(
    amount: Decimal, expected_status: str
) -> None:
    service = TicketService(
        InMemoryTicketRepository(),
        refund_approval_threshold=Decimal("100.00"),
    )
    request = CreateTicketRequest(
        order_id="ORD-4821",
        tenant_id="tenant-1",
        customer_message="Please review my refund request",
        requested_refund_amount=amount,
    )

    response = await service.open_ticket(request)

    assert response.status == expected_status


async def test_get_ticket_hides_tickets_from_other_tenants() -> None:
    service = TicketService(InMemoryTicketRepository(), Decimal("100.00"))
    response = await service.open_ticket(
        CreateTicketRequest(
            order_id="ORD-4821",
            tenant_id="tenant-1",
            customer_message="Please review my refund request",
        )
    )

    with pytest.raises(TicketNotFoundError):
        await service.get_ticket(response.ticket_id, tenant_id="tenant-2")


async def test_in_memory_repository_lists_tickets_by_tenant() -> None:
    repo = InMemoryTicketRepository()
    service = TicketService(repo, Decimal("100.00"))
    tenant_ticket = await service.open_ticket(
        CreateTicketRequest(
            order_id="ORD-4821",
            tenant_id="tenant-1",
            customer_message="Please review my refund request",
        )
    )
    await service.open_ticket(
        CreateTicketRequest(
            order_id="ORD-4822",
            tenant_id="tenant-2",
            customer_message="Please review my refund request",
        )
    )

    tickets = await repo.list_by_tenant("tenant-1")

    assert [ticket.ticket_id for ticket in tickets] == [tenant_ticket.ticket_id]


def test_json_formatter_serializes_structured_decimal_context() -> None:
    record = logging.LogRecord(
        name="support_copilot_service",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="ticket_created",
        args=(),
        exc_info=None,
    )
    record.event = "ticket_created"
    record.tenant_id = Decimal("42.50")

    payload = json.loads(JsonFormatter().format(record))

    assert payload["event"] == "ticket_created"
    assert payload["tenant_id"] == "42.50"
