"""Market-data REST API routes (Phase 1 — strictly read-only broker adapters)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from trademind.api.deps import (
    get_db_session,
    get_market_data_service,
    get_nse_calendar,
)
from trademind.domain.enums import CandleInterval
from trademind.domain.money import MoneyAmount
from trademind.market_data.calendar import NSEMarketCalendar
from trademind.market_data.provider import ProviderMetadata
from trademind.services.market_data import MarketDataService

market_data_router = APIRouter(prefix="/market-data", tags=["market-data"])

DbSessionDep = Annotated[Session, Depends(get_db_session)]
MarketDataServiceDep = Annotated[MarketDataService, Depends(get_market_data_service)]
CalendarDep = Annotated[NSEMarketCalendar, Depends(get_nse_calendar)]


def _to_iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC).isoformat()
    return dt.astimezone(UTC).isoformat()


class SyncInstrumentsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)


class SyncCandlesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)
    interval: CandleInterval = CandleInterval.ONE_DAY
    start: datetime
    end: datetime


class RefreshQuotesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbols: list[str] = Field(min_length=1, max_length=100)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)


class ProviderMappingOut(BaseModel):
    provider: str
    exchange_segment: str
    provider_token: str
    trading_symbol: str
    lot_size: int
    tick_size: MoneyAmount
    synced_at: datetime


class InstrumentOut(BaseModel):
    id: UUID
    symbol: str
    exchange: str
    name: str
    asset_class: str
    currency: str
    is_active: bool
    active_mapping: ProviderMappingOut | None = None


class InstrumentListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[InstrumentOut]


class InstrumentMappingResponse(BaseModel):
    id: UUID
    symbol: str
    exchange: str
    name: str
    asset_class: str
    currency: str
    is_active: bool
    mappings: list[ProviderMappingOut]


class CandleOut(BaseModel):
    open_time: datetime
    close_time: datetime
    open: MoneyAmount
    high: MoneyAmount
    low: MoneyAmount
    close: MoneyAmount
    volume: int
    provider: str


class FreshnessOut(BaseModel):
    is_stale: bool
    age_seconds: float | None
    reason: str


class CandlesResponse(BaseModel):
    symbol: str
    exchange: str
    interval: str
    count: int
    freshness: FreshnessOut
    candles: list[CandleOut]


class QuoteOut(BaseModel):
    quote_id: UUID
    instrument_id: UUID
    symbol: str
    exchange: str
    provider: str
    ltp: MoneyAmount
    open: MoneyAmount | None
    high: MoneyAmount | None
    low: MoneyAmount | None
    close: MoneyAmount | None
    volume: int | None
    net_change: MoneyAmount | None
    percent_change: MoneyAmount | None
    source_timestamp: datetime | None
    fetched_at: datetime
    is_stale: bool
    freshness_reason: str


class RefreshQuotesResponse(BaseModel):
    sync_run_id: UUID
    provider: str
    stored_count: int
    rejected_count: int
    unfetched_symbols: list[str]
    quotes: list[QuoteOut]


class SessionStatusOut(BaseModel):
    as_of_utc: str
    as_of_ist: str
    session_date: date
    is_trading_day: bool
    is_market_open: bool
    is_pre_open: bool
    holiday_name: str | None
    session_open_utc: str | None
    session_close_utc: str | None
    last_trading_day: date
    next_trading_day: date


class HolidayOut(BaseModel):
    date: date
    name: str


class CalendarResponse(BaseModel):
    session: SessionStatusOut
    upcoming_holidays: list[HolidayOut]


class MarketDataStatusResponse(BaseModel):
    provider: ProviderMetadata
    nse_session: SessionStatusOut
    counts: dict[str, int]


class FreshnessItemOut(BaseModel):
    instrument_id: UUID
    symbol: str
    exchange: str
    interval: str
    latest_candle_time: datetime | None
    candle_is_stale: bool
    candle_freshness_reason: str
    latest_quote_time: datetime | None
    quote_is_stale: bool
    quote_freshness_reason: str


class SyncRunOut(BaseModel):
    id: UUID
    provider: str
    sync_type: str
    status: str
    symbol: str | None
    interval: str | None
    fetched_count: int
    inserted_count: int
    updated_count: int
    duplicate_count: int
    rejected_count: int
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None


def _serialize_session(info: Any) -> SessionStatusOut:
    return SessionStatusOut(
        as_of_utc=_to_iso_utc(info.as_of_utc) or "",
        as_of_ist=info.as_of_ist.isoformat(),
        session_date=info.session_date,
        is_trading_day=info.is_trading_day,
        is_market_open=info.is_market_open,
        is_pre_open=info.is_pre_open,
        holiday_name=info.holiday_name,
        session_open_utc=_to_iso_utc(info.session_open_utc),
        session_close_utc=_to_iso_utc(info.session_close_utc),
        last_trading_day=info.last_trading_day,
        next_trading_day=info.next_trading_day,
    )


def _serialize_mapping(mapping: Any) -> ProviderMappingOut:
    return ProviderMappingOut(
        provider=mapping.provider,
        exchange_segment=mapping.exchange_segment,
        provider_token=mapping.provider_token,
        trading_symbol=mapping.trading_symbol,
        lot_size=mapping.lot_size,
        tick_size=Decimal(mapping.tick_size),
        synced_at=mapping.synced_at,
    )


@market_data_router.get(
    "/status",
    response_model=MarketDataStatusResponse,
    summary="Active market-data provider, NSE session state, and canonical row counts",
)
def market_data_status(
    session: DbSessionDep,
    service: MarketDataServiceDep,
) -> MarketDataStatusResponse:
    raw: dict[str, Any] = service.get_status(session)
    return MarketDataStatusResponse(
        provider=raw["provider"],
        nse_session=_serialize_session(raw["nse_session"]),
        counts=raw["counts"],
    )


@market_data_router.get(
    "/calendar",
    response_model=CalendarResponse,
    summary="NSE market calendar session status and upcoming holidays",
)
def market_calendar(
    calendar: CalendarDep,
    at: Annotated[
        datetime | None,
        Query(description="Optional ISO timestamp to inspect"),
    ] = None,
    holiday_limit: int = Query(default=10, ge=0, le=50),
) -> CalendarResponse:
    info = calendar.session_status(at)
    upcoming = calendar.upcoming_holidays(info.session_date, limit=holiday_limit)
    return CalendarResponse(
        session=_serialize_session(info),
        upcoming_holidays=[HolidayOut(date=day, name=name) for day, name in upcoming],
    )


@market_data_router.post(
    "/instruments/sync",
    summary="Discover instruments from active provider and upsert symbol/token mappings",
)
def sync_instruments(
    payload: SyncInstrumentsRequest,
    session: DbSessionDep,
    service: MarketDataServiceDep,
) -> dict[str, object]:
    return service.sync_instruments(session, exchange=payload.exchange)


@market_data_router.get(
    "/instruments",
    response_model=InstrumentListResponse,
    summary="List canonical instruments with active provider mappings",
)
def list_instruments(
    session: DbSessionDep,
    service: MarketDataServiceDep,
    exchange: str | None = Query(default=None, max_length=16),
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> InstrumentListResponse:
    rows, total = service.list_instruments(
        session,
        exchange=exchange,
        query=q,
        limit=limit,
        offset=offset,
    )
    items = [
        InstrumentOut(
            id=inst.id,
            symbol=inst.symbol,
            exchange=inst.exchange,
            name=inst.name,
            asset_class=inst.asset_class,
            currency=inst.currency,
            is_active=inst.is_active,
            active_mapping=_serialize_mapping(mapping) if mapping is not None else None,
        )
        for inst, mapping in rows
    ]
    return InstrumentListResponse(total=total, limit=limit, offset=offset, items=items)


@market_data_router.get(
    "/instruments/{symbol}/mapping",
    response_model=InstrumentMappingResponse,
    summary="Look up canonical instrument and provider token mappings",
)
def instrument_mapping(
    symbol: str,
    session: DbSessionDep,
    service: MarketDataServiceDep,
    exchange: str = Query(default="NSE", max_length=16),
) -> InstrumentMappingResponse:
    inst, mappings = service.get_instrument_mapping(session, symbol=symbol, exchange=exchange)
    return InstrumentMappingResponse(
        id=inst.id,
        symbol=inst.symbol,
        exchange=inst.exchange,
        name=inst.name,
        asset_class=inst.asset_class,
        currency=inst.currency,
        is_active=inst.is_active,
        mappings=[_serialize_mapping(m) for m in mappings],
    )


@market_data_router.post(
    "/candles/sync",
    summary="Fetch historical OHLCV candles, validate, deduplicate, and store in DB",
)
def sync_candles(
    payload: SyncCandlesRequest,
    session: DbSessionDep,
    service: MarketDataServiceDep,
) -> dict[str, object]:
    return service.sync_historical_candles(
        session,
        symbol=payload.symbol,
        exchange=payload.exchange,
        interval=payload.interval,
        start_utc=payload.start,
        end_utc=payload.end,
    )


@market_data_router.get(
    "/candles",
    response_model=CandlesResponse,
    summary="Query canonical stored OHLCV candles with freshness evaluation",
)
def get_candles(
    session: DbSessionDep,
    service: MarketDataServiceDep,
    symbol: str = Query(min_length=1, max_length=32),
    exchange: str = Query(default="NSE", max_length=16),
    interval: Annotated[CandleInterval, Query()] = CandleInterval.ONE_DAY,
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    limit: int = Query(default=200, ge=1, le=2000),
) -> CandlesResponse:
    result: dict[str, Any] = service.get_candles(
        session,
        symbol=symbol,
        exchange=exchange,
        interval=interval,
        start_utc=start,
        end_utc=end,
        limit=limit,
    )
    freshness: Any = result["freshness"]
    candles: Any = result["candles"]
    return CandlesResponse(
        symbol=str(result["symbol"]),
        exchange=str(result["exchange"]),
        interval=str(result["interval"]),
        count=int(result["count"]),
        freshness=FreshnessOut(
            is_stale=freshness.is_stale,
            age_seconds=freshness.age_seconds,
            reason=freshness.reason,
        ),
        candles=[
            CandleOut(
                open_time=row.open_time,
                close_time=row.close_time,
                open=Decimal(row.open),
                high=Decimal(row.high),
                low=Decimal(row.low),
                close=Decimal(row.close),
                volume=row.volume,
                provider=row.provider,
            )
            for row in candles
        ],
    )


@market_data_router.post(
    "/quotes/refresh",
    response_model=RefreshQuotesResponse,
    summary="Fetch quotes from provider, validate, check freshness, and persist",
)
def refresh_quotes(
    payload: RefreshQuotesRequest,
    session: DbSessionDep,
    service: MarketDataServiceDep,
) -> RefreshQuotesResponse:
    result: dict[str, Any] = service.refresh_quotes(
        session,
        symbols=payload.symbols,
        exchange=payload.exchange,
    )
    lookup: dict[UUID, Any] = result["instrument_lookup"]
    stored: list[Any] = result["quotes"]
    return RefreshQuotesResponse(
        sync_run_id=result["sync_run_id"],
        provider=str(result["provider"]),
        stored_count=int(result["stored_count"]),
        rejected_count=int(result["rejected_count"]),
        unfetched_symbols=list(result["unfetched_symbols"]),
        quotes=[
            QuoteOut(
                quote_id=q.id,
                instrument_id=q.instrument_id,
                symbol=lookup[q.instrument_id].symbol,
                exchange=lookup[q.instrument_id].exchange,
                provider=q.provider,
                ltp=Decimal(q.ltp),
                open=Decimal(q.open) if q.open is not None else None,
                high=Decimal(q.high) if q.high is not None else None,
                low=Decimal(q.low) if q.low is not None else None,
                close=Decimal(q.close) if q.close is not None else None,
                volume=q.volume,
                net_change=Decimal(q.net_change) if q.net_change is not None else None,
                percent_change=(
                    Decimal(q.percent_change) if q.percent_change is not None else None
                ),
                source_timestamp=q.source_timestamp,
                fetched_at=q.fetched_at,
                is_stale=q.is_stale,
                freshness_reason=q.freshness_reason,
            )
            for q in stored
        ],
    )


@market_data_router.get(
    "/quotes",
    response_model=list[QuoteOut],
    summary="List latest stored market quotes with recomputed freshness status",
)
def get_quotes(
    session: DbSessionDep,
    service: MarketDataServiceDep,
    symbols: str | None = Query(default=None, description="Comma-separated symbols"),
    exchange: str = Query(default="NSE", max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[QuoteOut]:
    symbol_list = symbols.split(",") if symbols else None
    rows = service.get_latest_quotes(
        session,
        symbols=symbol_list,
        exchange=exchange,
        limit=limit,
    )
    return [
        QuoteOut(
            quote_id=q.id,
            instrument_id=q.instrument_id,
            symbol=inst.symbol,
            exchange=inst.exchange,
            provider=q.provider,
            ltp=Decimal(q.ltp),
            open=Decimal(q.open) if q.open is not None else None,
            high=Decimal(q.high) if q.high is not None else None,
            low=Decimal(q.low) if q.low is not None else None,
            close=Decimal(q.close) if q.close is not None else None,
            volume=q.volume,
            net_change=Decimal(q.net_change) if q.net_change is not None else None,
            percent_change=Decimal(q.percent_change) if q.percent_change is not None else None,
            source_timestamp=q.source_timestamp,
            fetched_at=q.fetched_at,
            is_stale=is_stale,
            freshness_reason=reason,
        )
        for inst, q, is_stale, reason in rows
    ]


@market_data_router.get(
    "/freshness",
    response_model=list[FreshnessItemOut],
    summary="Freshness report for stored candles and quotes across tracked instruments",
)
def freshness_report(
    session: DbSessionDep,
    service: MarketDataServiceDep,
    interval: Annotated[CandleInterval, Query()] = CandleInterval.ONE_DAY,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[FreshnessItemOut]:
    rows: list[dict[str, Any]] = service.get_freshness_report(
        session,
        interval=interval,
        limit=limit,
    )
    return [FreshnessItemOut(**row) for row in rows]


@market_data_router.get(
    "/sync-runs",
    response_model=list[SyncRunOut],
    summary="Recent market-data ingestion audit history",
)
def list_sync_runs(
    session: DbSessionDep,
    service: MarketDataServiceDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[SyncRunOut]:
    runs = service.list_sync_runs(session, limit=limit)
    return [
        SyncRunOut(
            id=run.id,
            provider=run.provider,
            sync_type=run.sync_type,
            status=run.status,
            symbol=run.symbol,
            interval=run.interval,
            fetched_count=run.fetched_count,
            inserted_count=run.inserted_count,
            updated_count=run.updated_count,
            duplicate_count=run.duplicate_count,
            rejected_count=run.rejected_count,
            error_message=run.error_message,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        for run in runs
    ]
