from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from ..schemas.tickets import TicketDomain

_TICKET_COLUMNS = (
    "ticket_id, tenant_id, order_id, customer_message, "
    "requested_refund_amount, status, internal_notes, created_at"
)


def _ticket_from_row(row: dict[str, Any]) -> TicketDomain:
    return TicketDomain.model_validate(
        {**row, "internal_notes": tuple(row["internal_notes"])}
    )


class PostgresTicketRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def save(self, ticket: TicketDomain) -> TicketDomain:
        query = f"""
            INSERT INTO tickets ({_TICKET_COLUMNS})
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_TICKET_COLUMNS}
        """
        params = (
            ticket.ticket_id,
            ticket.tenant_id,
            ticket.order_id,
            ticket.customer_message,
            ticket.requested_refund_amount,
            ticket.status,
            Jsonb(list(ticket.internal_notes)),
            ticket.created_at,
        )

        async with self._pool.connection() as connection, connection.cursor(
            row_factory=dict_row
        ) as cursor:
            await cursor.execute(query, params)
            row = await cursor.fetchone()

        if row is None:
            raise RuntimeError("Ticket insert returned no row")
        return _ticket_from_row(row)

    async def get(self, ticket_id: str, tenant_id: str) -> TicketDomain | None:
        query = f"""
            SELECT {_TICKET_COLUMNS}
            FROM tickets
            WHERE ticket_id = %s AND tenant_id = %s
        """

        async with self._pool.connection() as connection, connection.cursor(
            row_factory=dict_row
        ) as cursor:
            await cursor.execute(query, (ticket_id, tenant_id))
            row = await cursor.fetchone()

        if row is None:
            return None
        return _ticket_from_row(row)

    async def list_by_tenant(self, tenant_id: str) -> list[TicketDomain]:
        query = f"""
            SELECT {_TICKET_COLUMNS}
            FROM tickets
            WHERE tenant_id = %s
            ORDER BY created_at DESC
        """

        async with self._pool.connection() as connection, connection.cursor(
            row_factory=dict_row
        ) as cursor:
            await cursor.execute(query, (tenant_id,))
            rows = await cursor.fetchall()

        return [_ticket_from_row(row) for row in rows]
