import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from ..exceptions import TicketNotFoundError
from ..repositories.ticket_repo import TicketRepository
from ..schemas.tickets import (
    CreateTicketRequest,
    TicketDomain,
    TicketResponse,
    TicketStatus,
)

logger = logging.getLogger(__name__)


class TicketService:
    def __init__(
        self,
        ticket_repo: TicketRepository,
        refund_approval_threshold: Decimal,
    ) -> None:
        self._ticket_repo = ticket_repo
        self._refund_approval_threshold = refund_approval_threshold

    async def open_ticket(self, req: CreateTicketRequest) -> TicketResponse:
        ticket_id = f"TKT-{uuid4().hex[:8].upper()}"
        status: TicketStatus

        if (
            req.requested_refund_amount is not None
            and req.requested_refund_amount > self._refund_approval_threshold
        ):
            status = "needs_approval"
            note = (
                f"Refund amount {req.requested_refund_amount} exceeds approval "
                f"threshold {self._refund_approval_threshold}; manual approval "
                "is required."
            )
        else:
            status = "open"
            note = "Ticket opened; refund approval is not required."

        ticket = TicketDomain(
            ticket_id=ticket_id,
            tenant_id=req.tenant_id,
            order_id=req.order_id,
            customer_message=req.customer_message,
            requested_refund_amount=req.requested_refund_amount,
            status=status,
            internal_notes=(note,),
            created_at=datetime.now(UTC),
        )
        saved = await self._ticket_repo.save(ticket)

        logger.info(
            "ticket_created",
            extra={
                "event": "ticket_created",
                "tenant_id": saved.tenant_id,
                "ticket_id": saved.ticket_id,
                "status": saved.status,
            },
        )

        return TicketResponse(
            ticket_id=saved.ticket_id,
            tenant_id=saved.tenant_id,
            order_id=saved.order_id,
            status=saved.status,
            requested_refund_amount=saved.requested_refund_amount,
            created_at=saved.created_at,
        )

    async def get_ticket(self, ticket_id: str, tenant_id: str) -> TicketResponse:
        ticket = await self._ticket_repo.get(ticket_id, tenant_id)
        if ticket is None:
            raise TicketNotFoundError(f"Ticket {ticket_id} not found")

        return TicketResponse(
            ticket_id=ticket.ticket_id,
            tenant_id=ticket.tenant_id,
            order_id=ticket.order_id,
            status=ticket.status,
            requested_refund_amount=ticket.requested_refund_amount,
            created_at=ticket.created_at,
        )
