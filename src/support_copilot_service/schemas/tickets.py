from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TicketStatus = Literal["open", "needs_approval", "resolved", "rejected"]


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    order_id: str = Field(pattern=r"^ORD-\d{4,}$")
    tenant_id: str = Field(min_length=1)
    customer_message: str = Field(min_length=10, max_length=2000)
    requested_refund_amount: Decimal | None = Field(default=None, decimal_places=2)

    @field_validator("order_id", mode="before")
    @classmethod
    def normalize_order_id(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @model_validator(mode="after")
    def validate_requested_refund_amount(self) -> "Ticket":
        if (
            self.requested_refund_amount is not None
            and self.requested_refund_amount <= 0
        ):
            raise ValueError("requested_refund_amount must be greater than 0")
        return self


CreateTicketRequest = Ticket


class TicketDomain(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticket_id: str
    tenant_id: str
    order_id: str
    customer_message: str
    requested_refund_amount: Decimal | None = None
    status: TicketStatus
    internal_notes: tuple[str, ...] = ()
    created_at: datetime


class TicketResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticket_id: str
    tenant_id: str
    order_id: str
    status: TicketStatus
    requested_refund_amount: Decimal | None = None
    created_at: datetime
