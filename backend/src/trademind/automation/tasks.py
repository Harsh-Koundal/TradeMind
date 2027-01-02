"""Celery tasks and lifecycle signals reusing the shared backend codebase (PAPER only)."""

import logging
import os
import socket
from typing import Any

from celery.signals import beat_init, worker_ready, worker_shutdown
from sqlalchemy.exc import SQLAlchemyError

from trademind.automation.celery_app import celery_app
from trademind.automation.models import WorkerRole, WorkerStatus
from trademind.automation.runtime import get_worker_runtime
from trademind.core.errors import AppError

logger = logging.getLogger(__name__)

# Only transient network/DB/broker failures are retried automatically.
RETRYABLE_EXCEPTIONS = (SQLAlchemyError, ConnectionError, TimeoutError, OSError)


def _worker_id(role: str) -> str:
    return f"trademind-{role}@{socket.gethostname()}:{os.getpid()}"


@worker_ready.connect
def _on_worker_ready(sender: Any = None, **_kwargs: Any) -> None:
    """Record initial heartbeat and recover any orphaned jobs from a previous crash."""
    try:
        runtime = get_worker_runtime()
        name = getattr(sender, "hostname", None) or _worker_id("worker")
        runtime.service.record_heartbeat(role=WorkerRole.WORKER, worker_name=name)
        recovery = runtime.service.recover_stale_jobs()
        logger.info("Celery worker ready", extra={"worker_name": name, **recovery})
    except Exception:
        logger.exception("Error during Celery worker_ready recovery hook")


@worker_shutdown.connect
def _on_worker_shutdown(sender: Any = None, **_kwargs: Any) -> None:
    """Mark worker offline cleanly on graceful stop and dispose engine."""
    try:
        runtime = get_worker_runtime()
        name = getattr(sender, "hostname", None) or _worker_id("worker")
        runtime.service.record_heartbeat(
            role=WorkerRole.WORKER,
            worker_name=name,
            status=WorkerStatus.OFFLINE,
        )
        runtime.close()
    except Exception:
        logger.exception("Error during Celery worker_shutdown hook")


@beat_init.connect
def _on_beat_init(**_kwargs: Any) -> None:
    """Record initial Beat scheduler heartbeat in DB and Redis."""
    try:
        runtime = get_worker_runtime()
        runtime.service.record_heartbeat(
            role=WorkerRole.BEAT,
            worker_name=f"trademind-beat@{socket.gethostname()}",
        )
    except Exception:
        logger.exception("Error during Celery beat_init hook")


@celery_app.task(
    name="trademind.automation.heartbeat",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    max_retries=2,
)
def heartbeat_task(self: Any) -> dict[str, Any]:
    runtime = get_worker_runtime()
    worker_name = getattr(self.request, "hostname", None) or _worker_id("worker")
    hb = runtime.service.record_heartbeat(role=WorkerRole.WORKER, worker_name=worker_name)
    return hb.model_dump(mode="json")


@celery_app.task(
    name="trademind.automation.pre_open_sync",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def pre_open_sync_task(self: Any, force: bool = False) -> dict[str, Any]:
    runtime = get_worker_runtime()
    worker_name = getattr(self.request, "hostname", None) or _worker_id("worker")
    job = runtime.service.run_market_data_sync(
        force=force,
        pre_open=True,
        worker_name=worker_name,
    )
    return job.model_dump(mode="json")


@celery_app.task(
    name="trademind.automation.market_data_sync",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def market_data_sync_task(self: Any, force: bool = False) -> dict[str, Any]:
    runtime = get_worker_runtime()
    worker_name = getattr(self.request, "hostname", None) or _worker_id("worker")
    job = runtime.service.run_market_data_sync(force=force, worker_name=worker_name)
    return job.model_dump(mode="json")


@celery_app.task(
    name="trademind.automation.strategy_cycle",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def strategy_cycle_task(self: Any, force: bool = False) -> dict[str, Any]:
    runtime = get_worker_runtime()
    worker_name = getattr(self.request, "hostname", None) or _worker_id("worker")
    job = runtime.service.run_strategy_cycle(force=force, worker_name=worker_name)
    return job.model_dump(mode="json")


@celery_app.task(
    name="trademind.automation.order_monitor",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def order_monitor_task(self: Any, force: bool = False) -> dict[str, Any]:
    runtime = get_worker_runtime()
    worker_name = getattr(self.request, "hostname", None) or _worker_id("worker")
    job = runtime.service.run_order_monitor(force=force, worker_name=worker_name)
    return job.model_dump(mode="json")


@celery_app.task(
    name="trademind.automation.daily_report",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    max_retries=3,
)
def daily_report_task(
    self: Any,
    report_date: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    runtime = get_worker_runtime()
    worker_name = getattr(self.request, "hostname", None) or _worker_id("worker")
    try:
        report = runtime.service.generate_daily_report(
            report_date=report_date,
            force=force,
            worker_name=worker_name,
        )
        return report.model_dump(mode="json")
    except AppError as exc:
        return {"skipped": True, "reason": exc.message}


@celery_app.task(
    name="trademind.automation.recover_stale_jobs",
    bind=True,
    autoretry_for=RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    max_retries=2,
)
def recover_stale_jobs_task(self: Any) -> dict[str, Any]:
    runtime = get_worker_runtime()
    _ = self
    return runtime.service.recover_stale_jobs()
