"""Celery application and market-aware Beat schedule (Asia/Kolkata timezone, PAPER only)."""

from typing import Any

from celery import Celery
from celery.schedules import crontab

from trademind.core.config import Settings, get_settings


def build_beat_schedule(settings: Settings) -> dict[str, dict[str, Any]]:
    """Build market-aware Celery Beat schedule evaluated in Asia/Kolkata timezone."""
    return {
        "trademind-pre-open-sync": {
            "task": "trademind.automation.pre_open_sync",
            "schedule": crontab(
                hour=settings.AUTOMATION_PRE_OPEN_SYNC_HOUR_IST,
                minute=settings.AUTOMATION_PRE_OPEN_SYNC_MINUTE_IST,
                day_of_week="mon-fri",
            ),
            "options": {"queue": "market_data"},
        },
        "trademind-market-data-refresh": {
            "task": "trademind.automation.market_data_sync",
            "schedule": float(settings.AUTOMATION_MARKET_DATA_INTERVAL_SECONDS),
            "options": {"queue": "market_data"},
        },
        "trademind-strategy-cycle": {
            "task": "trademind.automation.strategy_cycle",
            "schedule": float(settings.AUTOMATION_CYCLE_INTERVAL_SECONDS),
            "options": {"queue": "strategy"},
        },
        "trademind-order-position-monitor": {
            "task": "trademind.automation.order_monitor",
            "schedule": float(settings.AUTOMATION_MONITOR_INTERVAL_SECONDS),
            "options": {"queue": "monitor"},
        },
        "trademind-daily-report": {
            "task": "trademind.automation.daily_report",
            "schedule": crontab(
                hour=settings.AUTOMATION_DAILY_REPORT_HOUR_IST,
                minute=settings.AUTOMATION_DAILY_REPORT_MINUTE_IST,
                day_of_week="mon-fri",
            ),
            "options": {"queue": "maintenance"},
        },
        "trademind-restart-recovery": {
            "task": "trademind.automation.recover_stale_jobs",
            "schedule": 120.0,
            "options": {"queue": "maintenance"},
        },
        "trademind-heartbeat": {
            "task": "trademind.automation.heartbeat",
            "schedule": 30.0,
            "options": {"queue": "maintenance"},
        },
    }


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the shared Celery app for workers and Beat scheduler."""
    resolved = settings or _safe_settings_for_import()
    broker_url = resolved.celery_broker_url_value if resolved else "redis://127.0.0.1:6379/0"
    result_backend = (
        resolved.celery_result_backend_value if resolved else "redis://127.0.0.1:6379/0"
    )

    app = Celery(
        "trademind",
        broker=broker_url,
        backend=result_backend,
        include=["trademind.automation.tasks"],
    )

    app.conf.update(
        timezone="Asia/Kolkata",
        enable_utc=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        # Durability & restart recovery guarantees:
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        task_track_started=True,
        result_expires=86400,
        task_default_queue="celery",
        task_always_eager=resolved.CELERY_TASK_ALWAYS_EAGER if resolved else False,
        task_routes={
            "trademind.automation.pre_open_sync": {"queue": "market_data"},
            "trademind.automation.market_data_sync": {"queue": "market_data"},
            "trademind.automation.strategy_cycle": {"queue": "strategy"},
            "trademind.automation.order_monitor": {"queue": "monitor"},
            "trademind.automation.daily_report": {"queue": "maintenance"},
            "trademind.automation.recover_stale_jobs": {"queue": "maintenance"},
            "trademind.automation.heartbeat": {"queue": "maintenance"},
        },
        beat_schedule=build_beat_schedule(resolved) if resolved else {},
    )
    return app


def _safe_settings_for_import() -> Settings | None:
    try:
        return get_settings()
    except Exception:
        return None


celery_app = create_celery_app()
