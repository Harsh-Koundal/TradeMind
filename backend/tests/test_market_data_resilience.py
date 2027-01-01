"""Tests for RateLimiter and bounded RetryPolicy."""

import pytest

from trademind.market_data.resilience import (
    RateLimiter,
    RetryableError,
    RetryPolicy,
    execute_with_retry,
)


def test_rate_limiter_enforces_minimum_interval() -> None:
    now = [100.0]
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(2.0, clock=fake_clock, sleep=fake_sleep)  # 0.5s interval
    assert limiter.acquire() == 0.0
    now[0] += 0.1
    slept = limiter.acquire()
    assert pytest.approx(slept, abs=1e-6) == 0.4
    assert len(sleeps) == 1


def test_retry_policy_recovers_on_transient_failure() -> None:
    attempts = 0
    sleeps: list[float] = []

    def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RetryableError("rate limit", retry_after_seconds=0.25)
        return "ok"

    result = execute_with_retry(
        flaky,
        policy=RetryPolicy(max_retries=3, base_delay_seconds=0.1, max_delay_seconds=1.0),
        operation_name="test_flaky",
        sleep=sleeps.append,
    )
    assert result == "ok"
    assert attempts == 3
    assert sleeps == [0.25, 0.25]


def test_retry_policy_raises_after_exhaustion() -> None:
    attempts = 0

    def always_fail() -> None:
        nonlocal attempts
        attempts += 1
        raise RetryableError("down")

    with pytest.raises(RetryableError):
        execute_with_retry(
            always_fail,
            policy=RetryPolicy(max_retries=2, base_delay_seconds=0.0, jitter_ratio=0.0),
            operation_name="test_fail",
            sleep=lambda _s: None,
        )
    assert attempts == 3
