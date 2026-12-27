from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from support_copilot_service.repositories.postgres_ticket_repo import (
    PostgresTicketRepository,
)
from support_copilot_service.schemas.tickets import TicketDomain


@pytest.fixture
def ticket() -> TicketDomain:
    return TicketDomain(
        ticket_id="TKT-12345678",
        tenant_id="tenant-1",
        order_id="ORD-4821",
        customer_message="Please review my refund request",
        requested_refund_amount=Decimal("12.34"),
        status="open",
        internal_notes=("Ticket opened",),
        created_at=datetime(2026, 12, 27, tzinfo=UTC),
    )


@pytest.fixture
def database_cursor() -> tuple[MagicMock, AsyncMock]:
    cursor = MagicMock()
    cursor.execute = AsyncMock()
    cursor.fetchone = AsyncMock()
    cursor.fetchall = AsyncMock()
    cursor_context = MagicMock()
    cursor_context.__aenter__ = AsyncMock(return_value=cursor)
    cursor_context.__aexit__ = AsyncMock(return_value=None)

    connection = MagicMock()
    connection.cursor.return_value = cursor_context
    connection_context = MagicMock()
    connection_context.__aenter__ = AsyncMock(return_value=connection)
    connection_context.__aexit__ = AsyncMock(return_value=None)

    pool = MagicMock()
    pool.connection.return_value = connection_context
    return pool, cursor


def _ticket_row(ticket: TicketDomain) -> dict[str, Any]:
    row = ticket.model_dump()
    row["internal_notes"] = list(ticket.internal_notes)
    return row


@pytest.mark.asyncio
async def test_save_inserts_ticket_and_serializes_internal_notes(
    ticket: TicketDomain, database_cursor: tuple[MagicMock, AsyncMock]
) -> None:
    pool, cursor = database_cursor
    cursor.fetchone.return_value = _ticket_row(ticket)
    repository = PostgresTicketRepository(pool)

    saved_ticket = await repository.save(ticket)

    query, params = cursor.execute.await_args.args
    assert "INSERT INTO tickets" in query
    assert "RETURNING" in query
    assert params[:6] == (
        ticket.ticket_id,
        ticket.tenant_id,
        ticket.order_id,
        ticket.customer_message,
        ticket.requested_refund_amount,
        ticket.status,
    )
    assert isinstance(params[6], Jsonb)
    assert params[6].obj == list(ticket.internal_notes)
    assert saved_ticket == ticket
    pool.connection.assert_called_once_with()
    cursor_context = pool.connection.return_value.__aenter__.return_value.cursor
    cursor_context.assert_called_once_with(row_factory=dict_row)


@pytest.mark.asyncio
async def test_get_scopes_query_by_ticket_and_tenant(
    ticket: TicketDomain, database_cursor: tuple[MagicMock, AsyncMock]
) -> None:
    pool, cursor = database_cursor
    cursor.fetchone.return_value = _ticket_row(ticket)
    repository = PostgresTicketRepository(pool)

    found_ticket = await repository.get(ticket.ticket_id, ticket.tenant_id)

    query, params = cursor.execute.await_args.args
    assert "WHERE ticket_id = %s AND tenant_id = %s" in query
    assert params == (ticket.ticket_id, ticket.tenant_id)
    assert found_ticket == ticket


@pytest.mark.asyncio
async def test_get_returns_none_when_ticket_is_not_found(
    database_cursor: tuple[MagicMock, AsyncMock],
) -> None:
    pool, cursor = database_cursor
    cursor.fetchone.return_value = None
    repository = PostgresTicketRepository(pool)

    found_ticket = await repository.get("missing", "tenant-1")

    assert found_ticket is None


@pytest.mark.asyncio
async def test_save_raises_when_insert_returns_no_row(
    ticket: TicketDomain, database_cursor: tuple[MagicMock, AsyncMock]
) -> None:
    pool, cursor = database_cursor
    cursor.fetchone.return_value = None
    repository = PostgresTicketRepository(pool)

    with pytest.raises(RuntimeError, match="Ticket insert returned no row"):
        await repository.save(ticket)


@pytest.mark.asyncio
async def test_list_by_tenant_orders_newest_first(
    ticket: TicketDomain, database_cursor: tuple[MagicMock, AsyncMock]
) -> None:
    pool, cursor = database_cursor
    cursor.fetchall.return_value = [_ticket_row(ticket)]
    repository = PostgresTicketRepository(pool)

    tickets = await repository.list_by_tenant(ticket.tenant_id)

    query, params = cursor.execute.await_args.args
    assert "WHERE tenant_id = %s" in query
    assert "ORDER BY created_at DESC" in query
    assert params == (ticket.tenant_id,)
    assert tickets == [ticket]
