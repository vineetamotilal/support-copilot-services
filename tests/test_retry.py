import pytest

from support_copilot_service.clients.retry import (
    compute_backoff_seconds,
    is_retryable_status,
)


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [
        ("2", 2.0),
        ("100", 8.0),
    ],
)
def test_retry_after_is_parsed_and_capped(
    retry_after: str, expected: float
) -> None:
    assert compute_backoff_seconds(0, retry_after=retry_after) == expected


@pytest.mark.parametrize("retry_after", ["invalid", "-1"])
def test_invalid_retry_after_uses_jitter(
    monkeypatch: pytest.MonkeyPatch, retry_after: str
) -> None:
    monkeypatch.setattr(
        "support_copilot_service.clients.retry.random.uniform",
        lambda lower, upper: upper,
    )

    assert compute_backoff_seconds(2, retry_after=retry_after) == 2.0


def test_backoff_uses_full_jitter_with_capped_exponential_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bounds: list[tuple[float, float]] = []

    def uniform(lower: float, upper: float) -> float:
        bounds.append((lower, upper))
        return lower

    monkeypatch.setattr("support_copilot_service.clients.retry.random.uniform", uniform)

    assert compute_backoff_seconds(10) == 0.0
    assert bounds == [(0.0, 8.0)]


def test_backoff_never_exceeds_custom_max_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "support_copilot_service.clients.retry.random.uniform",
        lambda lower, upper: upper,
    )

    assert compute_backoff_seconds(10, max_delay=3.0) == 3.0
    assert compute_backoff_seconds(0, max_delay=3.0, retry_after="20") == 3.0


@pytest.mark.parametrize("status_code", [429, 500, 502, 503, 504])
def test_retryable_statuses(status_code: int) -> None:
    assert is_retryable_status(status_code)


@pytest.mark.parametrize("status_code", [200, 400, 401, 404, 501, 505])
def test_non_retryable_statuses(status_code: int) -> None:
    assert not is_retryable_status(status_code)
