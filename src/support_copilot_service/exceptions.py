class SupportCopilotError(Exception):
    """Base exception for support copilot domain errors."""


class OrderNotFoundError(SupportCopilotError):
    pass


class TicketNotFoundError(SupportCopilotError):
    pass


class InvalidRefundRequestError(SupportCopilotError):
    pass
