from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TicketClassification(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    category: Literal[
        "damaged_item",
        "late_delivery",
        "billing_issue",
        "account_access",
        "policy_question",
        "other",
    ]
    urgency: Literal["low", "medium", "high", "critical"]
    needs_human_review: bool
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=5, max_length=300)


class TicketExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: str | None = Field(default=None, pattern=r"^ORD-\d{4,}$")
    requested_refund_amount: Decimal | None = Field(
        default=None, gt=0, decimal_places=2
    )
    currency: Literal["INR", "USD"] | None = None
    reason: str | None = Field(default=None, max_length=500)
    missing_fields: tuple[str, ...] = ()

    @field_validator("order_id", mode="before")
    @classmethod
    def normalize_order_id(cls, value: Any) -> Any:
        if isinstance(value, str):
            normalized = value.strip().upper()
            return normalized or None
        return value


class LLMCallResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float
    attempts: int
