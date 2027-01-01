"""Phase 2 research REST API routes (strictly read-only — never executes orders)."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from trademind.api.deps import get_db_session, get_research_service
from trademind.domain.enums import CandleInterval
from trademind.research.models import (
    IndicatorSnapshot,
    ScreenCriteria,
    ScreenMatchItem,
    SignalAction,
    SignalCandidate,
    StrategyMetadata,
)
from trademind.services.research import ResearchService

research_router = APIRouter(prefix="/research", tags=["research"])

DbSessionDep = Annotated[Session, Depends(get_db_session)]
ResearchServiceDep = Annotated[ResearchService, Depends(get_research_service)]


class IndicatorsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)
    interval: CandleInterval = CandleInterval.ONE_DAY
    as_of: datetime | None = None
    benchmark_symbol: str | None = "NIFTYBEES"


class EvaluateStrategyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    strategy_id: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)
    interval: CandleInterval = CandleInterval.ONE_DAY
    as_of: datetime | None = None
    params: dict[str, Any] | None = None
    benchmark_symbol: str | None = "NIFTYBEES"
    persist: bool = True


class ScreenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)
    interval: CandleInterval = CandleInterval.ONE_DAY
    symbols: list[str] | None = Field(default=None, max_length=200)
    as_of: datetime | None = None
    benchmark_symbol: str | None = "NIFTYBEES"
    strategy_id: str | None = None
    strategy_params: dict[str, Any] | None = None
    criteria: ScreenCriteria = Field(default_factory=ScreenCriteria)
    limit: int = Field(default=100, ge=1, le=200)


class ScreenResponse(BaseModel):
    total_evaluated: int
    matched_count: int
    skipped_count: int
    matches: list[ScreenMatchItem]
    skipped: list[ScreenMatchItem]


@research_router.get(
    "/strategies",
    response_model=list[StrategyMetadata],
    summary="List versioned experimental research strategies and default parameters",
)
def list_strategies(service: ResearchServiceDep) -> list[StrategyMetadata]:
    return service.list_strategies()


@research_router.post(
    "/indicators",
    response_model=IndicatorSnapshot,
    summary="Compute deterministic indicators on completed candles only",
)
def compute_indicators(
    payload: IndicatorsRequest,
    session: DbSessionDep,
    service: ResearchServiceDep,
) -> IndicatorSnapshot:
    return service.compute_indicators(
        session,
        symbol=payload.symbol,
        exchange=payload.exchange,
        interval=payload.interval,
        as_of_utc=payload.as_of,
        benchmark_symbol=payload.benchmark_symbol,
    )


@research_router.post(
    "/signals/evaluate",
    response_model=SignalCandidate,
    summary="Evaluate a versioned strategy -> BUY/SELL/HOLD candidate (no order execution)",
)
def evaluate_strategy(
    payload: EvaluateStrategyRequest,
    session: DbSessionDep,
    service: ResearchServiceDep,
) -> SignalCandidate:
    return service.evaluate_strategy(
        session,
        strategy_id=payload.strategy_id,
        symbol=payload.symbol,
        exchange=payload.exchange,
        interval=payload.interval,
        as_of_utc=payload.as_of,
        params=payload.params,
        benchmark_symbol=payload.benchmark_symbol,
        persist=payload.persist,
    )


@research_router.get(
    "/signals",
    response_model=list[SignalCandidate],
    summary="List persisted research signal candidates with live expiration evaluation",
)
def list_signals(
    session: DbSessionDep,
    service: ResearchServiceDep,
    symbol: Annotated[str | None, Query(max_length=32)] = None,
    strategy_id: Annotated[str | None, Query(max_length=64)] = None,
    action: Annotated[SignalAction | None, Query()] = None,
    include_expired: Annotated[bool, Query()] = True,
    as_of: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SignalCandidate]:
    return service.list_signals(
        session,
        symbol=symbol,
        strategy_id=strategy_id,
        action=action,
        include_expired=include_expired,
        as_of_utc=as_of,
        limit=limit,
    )


@research_router.post(
    "/screen",
    response_model=ScreenResponse,
    summary="Screen stocks using technical indicators and/or a versioned strategy",
)
def screen_stocks(
    payload: ScreenRequest,
    session: DbSessionDep,
    service: ResearchServiceDep,
) -> ScreenResponse:
    matched, skipped, total = service.screen_stocks(
        session,
        exchange=payload.exchange,
        interval=payload.interval,
        criteria=payload.criteria,
        symbols=payload.symbols,
        as_of_utc=payload.as_of,
        benchmark_symbol=payload.benchmark_symbol,
        strategy_id=payload.strategy_id,
        strategy_params=payload.strategy_params,
        limit=payload.limit,
    )
    return ScreenResponse(
        total_evaluated=total,
        matched_count=len(matched),
        skipped_count=len(skipped),
        matches=matched,
        skipped=skipped,
    )
