"""Rate limiting and controlled retry helpers for read-only market-data calls."""

import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)


class RetryableError(Exception):
    """Indicates a transient read-only failure eligible for bounded retry."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class RateLimiter:
    """Thread-safe minimum-interval rate limiter using monotonic clock."""

    def __init__(
        self,
        requests_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be strictly positive.")
        self._min_interval = 1.0 / requests_per_second
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_allowed_at = 0.0

    @property
    def min_interval_seconds(self) -> float:
        """Minimum seconds enforced between consecutive requests."""
        return self._min_interval

    def acquire(self) -> float:
        """Block until the next request slot is available; return seconds slept."""
        with self._lock:
            now = self._clock()
            wait_seconds = max(0.0, self._next_allowed_at - now)
            if wait_seconds > 0:
                self._sleep(wait_seconds)
                now = self._clock()
            self._next_allowed_at = now + self._min_interval
            return wait_seconds


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded exponential backoff retry policy with optional jitter."""

    max_retries: int = 3
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 8.0
    jitter_ratio: float = 0.2

    def compute_delay(self, attempt: int, *, retry_after_seconds: float | None = None) -> float:
        """Compute delay before retrying after failed 0-indexed `attempt`."""
        if retry_after_seconds is not None and retry_after_seconds >= 0:
            return min(retry_after_seconds, self.max_delay_seconds)
        raw_delay = float(min(self.base_delay_seconds * (2**attempt), self.max_delay_seconds))
        if self.jitter_ratio > 0 and raw_delay > 0:
            jitter = random.uniform(0.0, raw_delay * self.jitter_ratio)
            return float(min(raw_delay + jitter, self.max_delay_seconds))
        return raw_delay


def execute_with_retry[T](
    operation: Callable[[], T],
    *,
    policy: RetryPolicy,
    operation_name: str,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Run a safe idempotent read-only operation with controlled retries."""
    attempt = 0
    while True:
        try:
            return operation()
        except RetryableError as exc:
            if attempt >= policy.max_retries:
                logger.warning(
                    "Exhausted market-data retries",
                    extra={
                        "operation": operation_name,
                        "attempts": attempt + 1,
                        "error": str(exc),
                    },
                )
                raise
            delay = policy.compute_delay(
                attempt,
                retry_after_seconds=exc.retry_after_seconds,
            )
            logger.info(
                "Retrying transient market-data failure",
                extra={
                    "operation": operation_name,
                    "attempt": attempt + 1,
                    "max_retries": policy.max_retries,
                    "delay_seconds": round(delay, 3),
                },
            )
            if delay > 0:
                sleep(delay)
            attempt += 1
