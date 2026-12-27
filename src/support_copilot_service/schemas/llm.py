from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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
