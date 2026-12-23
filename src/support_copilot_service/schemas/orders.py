from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

OrderStatus = Literal["delivered", "shipped", "cancelled", "refunded"]


class Order(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    order_id: str = Field(pattern=r"^ORD-\d{4,}$")
    tenant_id: str = Field(min_length=1)
    customer_id: str = Field(min_length=1)
    amount: Decimal = Field(gt=0, decimal_places=2)
    currency: Literal["INR", "USD"]
    status: OrderStatus
    delivered_at: datetime | None = None

    @model_validator(mode="after")
    def require_delivered_at(self) -> "Order":
        if self.status == "delivered" and self.delivered_at is None:
            raise ValueError("delivered orders must include delivered_at")
        return self
