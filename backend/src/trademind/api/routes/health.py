"""Health, readiness, and system info routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import Engine

from trademind.api.deps import get_app_settings, get_db_engine
from trademind.core.config import Settings
from trademind.domain.models import HealthResponse, ReadinessResponse, SystemInfoResponse
from trademind.services.health import (
    build_health_response,
    build_readiness_response,
    build_system_info_response,
)

health_router = APIRouter(tags=["health"])
system_router = APIRouter(prefix="/system", tags=["system"])

SettingsDep = Annotated[Settings, Depends(get_app_settings)]
EngineDep = Annotated[Engine, Depends(get_db_engine)]


@health_router.get("/health", response_model=HealthResponse, summary="Liveness probe")
def health_check(settings: SettingsDep) -> HealthResponse:
    """Return service liveness without checking external dependencies."""
    return build_health_response(settings)


@health_router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Service is not ready"}},
    summary="Readiness probe",
)
def readiness_check(response: Response, engine: EngineDep) -> ReadinessResponse:
    """Verify PostgreSQL connectivity and database migration revision."""
    result = build_readiness_response(engine)
    if result.status != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


@system_router.get(
    "/info",
    response_model=SystemInfoResponse,
    summary="Phase 0 platform metadata and capabilities",
)
def system_info(settings: SettingsDep) -> SystemInfoResponse:
    """Expose non-sensitive platform configuration and feature flags."""
    return build_system_info_response(settings)
