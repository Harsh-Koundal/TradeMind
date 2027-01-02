"""Read-only risk settings and execution safety guardrail endpoint."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.services.orders import OrderManagementSystem

risk_router = APIRouter(prefix="/risk", tags=["risk"])


class RiskSettingsView(BaseModel):
    execution_mode: Literal["PAPER"] = "PAPER"
    read_only_config: Literal[True] = True
    kill_switch_enabled: bool
    max_exposure_inr: Decimal
    max_symbol_inr: Decimal
    max_loss_inr: Decimal
    max_positions: int
    fee_bps: int
    spread_bps: int
    slippage_bps: int
    lots_per_event: int
    quote_max_age_seconds: int
    daily_candle_max_age_days: int
    intraday_candle_max_age_seconds: int
    pending_order_max_age_minutes: int
    position_loss_alert_pct: Decimal
    market_data_provider: str
    ai_provider: str
    ai_daily_budget_usd: Decimal
    ai_research_enabled: bool
    auto_execute_approved: bool
    note: str = (
        "Risk guardrails are enforced server-side from validated environment variables "
        "and cannot be weakened from the browser. Use Emergency Controls to pause or stop."
    )


@risk_router.get(
    "/settings",
    response_model=RiskSettingsView,
    summary="Read active server-enforced PAPER risk limits and cost assumptions",
)
def get_risk_settings(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> RiskSettingsView:
    kill_enabled = OrderManagementSystem(db, settings).switch()
    return RiskSettingsView(
        kill_switch_enabled=kill_enabled,
        max_exposure_inr=settings.PAPER_MAX_EXPOSURE_INR,
        max_symbol_inr=settings.PAPER_MAX_SYMBOL_INR,
        max_loss_inr=settings.PAPER_MAX_LOSS_INR,
        max_positions=settings.PAPER_MAX_POSITIONS,
        fee_bps=settings.PAPER_FEE_BPS,
        spread_bps=settings.PAPER_SPREAD_BPS,
        slippage_bps=settings.PAPER_SLIPPAGE_BPS,
        lots_per_event=settings.PAPER_LOTS_PER_EVENT,
        quote_max_age_seconds=settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS,
        daily_candle_max_age_days=settings.MARKET_DATA_DAILY_CANDLE_MAX_AGE_DAYS,
        intraday_candle_max_age_seconds=settings.MARKET_DATA_INTRADAY_CANDLE_MAX_AGE_SECONDS,
        pending_order_max_age_minutes=settings.AUTOMATION_PENDING_ORDER_MAX_AGE_MINUTES,
        position_loss_alert_pct=settings.AUTOMATION_POSITION_LOSS_ALERT_PCT,
        market_data_provider=settings.MARKET_DATA_PROVIDER.value,
        ai_provider=settings.AI_PROVIDER,
        ai_daily_budget_usd=settings.AI_DAILY_BUDGET_USD,
        ai_research_enabled=settings.AUTOMATION_AI_RESEARCH_ENABLED,
        auto_execute_approved=settings.AUTOMATION_AUTO_EXECUTE_APPROVED,
    )
