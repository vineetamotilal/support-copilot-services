from typing import Protocol

from ..schemas.tickets import TicketDomain


class TicketRepository(Protocol):
    async def save(self, ticket: TicketDomain) -> TicketDomain: ...

    async def get(self, ticket_id: str, tenant_id: str) -> TicketDomain | None: ...

    async def list_by_tenant(self, tenant_id: str) -> list[TicketDomain]: ...


class InMemoryTicketRepository:
    def __init__(self) -> None:
        self._tickets: dict[str, TicketDomain] = {}

    async def save(self, ticket: TicketDomain) -> TicketDomain:
        stored_ticket = ticket.model_copy(deep=True)
        self._tickets[ticket.ticket_id] = stored_ticket
        return stored_ticket.model_copy(deep=True)

    async def get(self, ticket_id: str, tenant_id: str) -> TicketDomain | None:
        ticket = self._tickets.get(ticket_id)
        if ticket is None or ticket.tenant_id != tenant_id:
            return None
        return ticket

    async def list_by_tenant(self, tenant_id: str) -> list[TicketDomain]:
        return [
            ticket for ticket in self._tickets.values() if ticket.tenant_id == tenant_id
        ]
