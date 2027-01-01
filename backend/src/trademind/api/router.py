"""Aggregated versioned API router."""

from fastapi import APIRouter

from trademind.api.routes.health import system_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(system_router)
