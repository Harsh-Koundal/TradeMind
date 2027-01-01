"""Health, readiness, and system metadata service functions."""

from typing import Literal

from sqlalchemy import Engine

from trademind.core.config import Settings
from trademind.db.session import check_migrations_status, ping_database
from trademind.domain.enums import ExecutionMode
from trademind.domain.models import (
    ComponentCheck,
    HealthResponse,
    PlatformCapabilities,
    ReadinessResponse,
    SystemInfoResponse,
)


def build_health_response(settings: Settings) -> HealthResponse:
    """Build liveness payload (does not touch external dependencies)."""
    return HealthResponse(
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
        execution_mode=ExecutionMode.PAPER,
    )


def build_readiness_response(engine: Engine) -> ReadinessResponse:
    """Check PostgreSQL connectivity and Alembic migration head revision."""
    db_ok, db_detail = ping_database(engine)
    db_check = ComponentCheck(status="ok" if db_ok else "unavailable", detail=db_detail)

    if db_ok:
        mig_status, mig_detail = check_migrations_status(engine)
        resolved_status: Literal["ok", "pending", "unavailable"]
        if mig_status == "ok":
            resolved_status = "ok"
        elif mig_status == "pending":
            resolved_status = "pending"
        else:
            resolved_status = "unavailable"
        migration_check = ComponentCheck(
            status=resolved_status,
            detail=mig_detail,
        )
    else:
        migration_check = ComponentCheck(
            status="unavailable",
            detail="Skipped migration check because database is unavailable.",
        )

    is_ready = db_check.status == "ok" and migration_check.status == "ok"
    return ReadinessResponse(
        status="ready" if is_ready else "not_ready",
        execution_mode=ExecutionMode.PAPER,
        checks={
            "database": db_check,
            "migrations": migration_check,
        },
    )


def build_system_info_response(settings: Settings) -> SystemInfoResponse:
    """Return Phase 0 platform metadata and explicit capability flags."""
    return SystemInfoResponse(
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
        execution_mode=ExecutionMode.PAPER,
        supported_execution_modes=[ExecutionMode.PAPER],
        default_base_currency=settings.DEFAULT_BASE_CURRENCY,
        localhost_only=settings.is_localhost_only,
        capabilities=PlatformCapabilities(
            localhost_only_default=settings.is_localhost_only,
        ),
    )
