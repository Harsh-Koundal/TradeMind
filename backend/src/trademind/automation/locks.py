"""Redis connectivity probe, distributed job lock, and TTL heartbeat helpers."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import redis
from redis.exceptions import RedisError

from trademind.automation.models import RedisHealthView
from trademind.core.logging import redact_text

logger = logging.getLogger(__name__)

LOCK_PREFIX = "trademind:lock:"
HEARTBEAT_PREFIX = "trademind:heartbeat:"

# Atomic compare-and-delete so a worker never unlocks another worker's lock.
_RELEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


def build_redis_client(redis_url: str, *, socket_timeout: float = 2.0) -> redis.Redis:
    """Create a Redis client configured with short timeouts for health/lock checks."""
    return redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=socket_timeout,
        socket_timeout=socket_timeout,
        decode_responses=True,
    )


def ping_redis(client: redis.Redis | None) -> RedisHealthView:
    """Check Redis liveness without leaking URLs or credentials."""
    if client is None:
        return RedisHealthView(connected=False, detail="Redis client not configured.")
    try:
        ok = bool(client.ping())
        return RedisHealthView(
            connected=ok,
            detail="Redis connection is healthy." if ok else "Redis ping returned false.",
        )
    except RedisError as exc:
        return RedisHealthView(
            connected=False,
            detail=redact_text(f"Redis unavailable ({type(exc).__name__})."),
        )


@contextmanager
def redis_job_lock(
    client: redis.Redis | None,
    lock_name: str,
    *,
    ttl_seconds: int = 120,
) -> Iterator[bool]:
    """Best-effort distributed lock preventing overlapping Celery executions.

    Yields True if the lock was acquired (or Redis is unavailable so DB idempotency
    keys take over as the durable guard), False if another live worker holds the lock.
    """
    if client is None:
        yield True
        return

    key = f"{LOCK_PREFIX}{lock_name}"
    token = str(uuid4())
    acquired = False
    try:
        acquired = bool(client.set(key, token, nx=True, ex=max(5, ttl_seconds)))
    except RedisError as exc:
        logger.warning(
            "Redis lock unavailable; falling back to DB idempotency guard",
            extra={"lock_name": lock_name, "error_type": type(exc).__name__},
        )
        yield True
        return

    if not acquired:
        yield False
        return

    try:
        yield True
    finally:
        try:
            client.eval(_RELEASE_LUA, 1, key, token)
        except RedisError:
            logger.warning("Failed to release Redis lock", extra={"lock_name": lock_name})


def write_redis_heartbeat(
    client: redis.Redis | None,
    *,
    worker_name: str,
    role: str,
    ttl_seconds: int = 90,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Write a short-TTL heartbeat key in Redis for fast liveness checks."""
    if client is None:
        return False
    payload = {
        "worker_name": worker_name,
        "role": role,
        "execution_mode": "PAPER",
        "timestamp": datetime.now(UTC).isoformat(),
        "metadata": metadata or {},
    }
    try:
        client.set(
            f"{HEARTBEAT_PREFIX}{worker_name}",
            json.dumps(payload, default=str),
            ex=max(10, ttl_seconds),
        )
        return True
    except RedisError as exc:
        logger.warning(
            "Failed writing Redis heartbeat",
            extra={"worker_name": worker_name, "error_type": type(exc).__name__},
        )
        return False
