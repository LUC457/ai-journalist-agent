import pytest

from src.config import Settings, with_rate_limit_retry


class RateLimitError(Exception):
    status_code = 429


def test_rate_limit_retry_uses_exponential_backoff():
    calls = 0
    delays = []

    def operation():
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RateLimitError()
        return "ok"

    result = with_rate_limit_retry(
        operation,
        Settings(_env_file=None, rate_limit_retries=2, retry_backoff_seconds=0.25),
        sleep=delays.append,
        jitter=lambda: 0,
    )

    assert result == "ok"
    assert delays == [0.25, 0.5]
    assert calls == 3


def test_non_retryable_errors_are_raised_immediately():
    calls = 0

    def operation():
        nonlocal calls
        calls += 1
        raise ValueError("invalid input")

    with pytest.raises(ValueError, match="invalid input"):
        with_rate_limit_retry(operation, Settings(_env_file=None), sleep=lambda _: None)

    assert calls == 1
