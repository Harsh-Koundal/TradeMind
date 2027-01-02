"""Aggregated versioned API router."""

from fastapi import APIRouter

from trademind.api.routes.ai_research import ai_router
from trademind.api.routes.automation import automation_router
from trademind.api.routes.backtests import backtests_router
from trademind.api.routes.forward import forward_router
from trademind.api.routes.handoff import handoff_router
from trademind.api.routes.health import system_router
from trademind.api.routes.market_data import market_data_router
from trademind.api.routes.orders import orders_router
from trademind.api.routes.portfolio import portfolio_router
from trademind.api.routes.research import research_router
from trademind.api.routes.risk import risk_router
from trademind.api.routes.ws import ws_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(system_router)
api_v1_router.include_router(market_data_router)
api_v1_router.include_router(research_router)
api_v1_router.include_router(portfolio_router)
api_v1_router.include_router(orders_router)
api_v1_router.include_router(backtests_router)
api_v1_router.include_router(ai_router)
api_v1_router.include_router(automation_router)
api_v1_router.include_router(risk_router)
api_v1_router.include_router(ws_router)
api_v1_router.include_router(forward_router)
api_v1_router.include_router(handoff_router)
