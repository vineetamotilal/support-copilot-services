import random


def compute_backoff_seconds(
    attempt: int,
    base_delay: float = 0.5,
    max_delay: float = 8.0,
    retry_after: str | None = None,
) -> float:
    if retry_after is not None:
        try:
            retry_after_seconds = float(retry_after)
        except ValueError:
            pass
        else:
            if retry_after_seconds >= 0.0:
                return min(max_delay, retry_after_seconds)

    delay_limit = min(max_delay, base_delay * (2**attempt))
    return random.uniform(0.0, delay_limit)


def is_retryable_status(status_code: int) -> bool:
    return status_code in {429, 500, 502, 503, 504}
