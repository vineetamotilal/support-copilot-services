class SupportCopilotError(Exception):
    """Base exception for support copilot domain errors."""


class LLMServiceError(SupportCopilotError):
    """Base exception for language model service errors."""

    def __init__(
        self, message: str, *, attempts: int = 0, latency_ms: float = 0.0
    ) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.latency_ms = latency_ms


class LLMRateLimitError(LLMServiceError):
    pass


class LLMTimeoutError(LLMServiceError):
    pass


class LLMUpstreamError(LLMServiceError):
    pass


class LLMSchemaValidationError(LLMServiceError):
    pass


class OrderNotFoundError(SupportCopilotError):
    pass


class TicketNotFoundError(SupportCopilotError):
    pass


class InvalidRefundRequestError(SupportCopilotError):
    pass
