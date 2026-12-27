class SupportCopilotError(Exception):
    """Base exception for support copilot domain errors."""


class LLMServiceError(SupportCopilotError):
    """Base exception for language model service errors."""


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
