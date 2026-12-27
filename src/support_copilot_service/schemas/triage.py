from pydantic import BaseModel, ConfigDict

from .llm import TicketClassification, TicketExtraction


class TriageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str
    customer_message: str


class LLMUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class ClassifyResponse(BaseModel):
    classification: TicketClassification
    fallback_used: bool
    model: str
    usage: LLMUsage


class ExtractResponse(BaseModel):
    extraction: TicketExtraction
    fallback_used: bool
    model: str
    usage: LLMUsage
