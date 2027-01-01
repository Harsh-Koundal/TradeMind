"""Bounded canonical history snapshots and transactional replay persistence."""

import hashlib
import json
from datetime import UTC, datetime, time, timedelta
from decimal import localcontext
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from trademind.core.config import Settings
from trademind.core.errors import AppError, ConflictError, NotFoundError
from trademind.db.base import utc_now
from trademind.db.models import BacktestRun, PortfolioEntry
from trademind.db.models import InstrumentProviderMappingRecord as Mapping
from trademind.db.models import InstrumentRecord as Instrument
from trademind.db.models import OHLCVCandleRecord as Candle
from trademind.domain.backtests import BacktestRequest, Inputs, Report, StrategySpec, Summary
from trademind.domain.enums import CandleInterval
from trademind.domain.money import MAX_ABS_QUANTITY
from trademind.domain.portfolio import Entry
from trademind.market_data.calendar import IST, NSE_SESSION_CLOSE, NSE_SESSION_OPEN
from trademind.market_data.provider import INTERVAL_DURATION_MINUTES
from trademind.research.models import CompletedCandleBar
from trademind.research.strategies.base import StrategyRegistry
from trademind.services.replay import Replay
from trademind.services.research import build_default_strategy_registry, to_completed_bar

ENGINE_VERSION = "1.0.0"
MAX_BARS = 500


def _bars(
    db: Session, key: UUID, provider: str, request: BacktestRequest, cutoff: datetime
) -> list[CompletedCandleBar]:
    # Daily feeds can label the session with midnight IST, before its actual open.
    daily = request.interval == CandleInterval.ONE_DAY and request.exchange == "NSE"
    start = request.start - timedelta(hours=9, minutes=15) if daily else request.start
    duration = timedelta(minutes=INTERVAL_DURATION_MINUTES[request.interval])
    candles = db.scalars(
        select(Candle)
        .where(
            Candle.instrument_id == key,
            Candle.provider == provider,
            Candle.interval == request.interval.value,
            Candle.open_time >= start,
            Candle.close_time <= cutoff,
        )
        .order_by(Candle.open_time)
        .limit(MAX_BARS + 2)
    )
    bars: list[CompletedCandleBar] = []
    for row in candles:
        bar = to_completed_bar(row)
        local = bar.open_time.astimezone(IST)
        if daily and local.time() == time.min:
            opening = datetime.combine(local.date(), NSE_SESSION_OPEN, tzinfo=IST).astimezone(UTC)
            bar = bar.model_copy(
                update={
                    "open_time": opening,
                    "close_time": datetime.combine(
                        local.date(), NSE_SESSION_CLOSE, tzinfo=IST
                    ).astimezone(UTC),
                }
            )
        if bar.open_time < request.start or bar.close_time > cutoff:
            continue
        if (
            bar.close_time - bar.open_time != duration
            or (bars and bar.open_time < bars[-1].close_time)
            or not bar.low <= bar.open <= bar.high
            or not bar.low <= bar.close <= bar.high
        ):
            raise ConflictError("Invalid or overlapping OHLCV history.")
        bars.append(bar)
    if len(bars) > MAX_BARS:
        raise ConflictError(f"Select a window with at most {MAX_BARS} candles.")
    return bars


def _capture(
    db: Session, settings: Settings, request: BacktestRequest, registry: StrategyRegistry
) -> Inputs:
    selected = request.strategies or {s.strategy_id: {} for s in registry.list_all()}
    specs = {}
    for key, params in sorted(selected.items()):
        strategy = registry.get(key)
        if not strategy:
            raise NotFoundError("Unknown research strategy.")
        try:
            parsed = strategy.parse_params(params)
        except ValidationError as error:
            raise AppError(
                code="INVALID_PARAMETERS", status_code=422, message="Invalid strategy parameters."
            ) from error
        specs[key] = StrategySpec(version=strategy.version, params=parsed.model_dump(mode="json"))
    provider = settings.MARKET_DATA_PROVIDER.value
    row = db.execute(
        select(Instrument, Mapping)
        .join(Mapping)
        .where(
            Instrument.symbol == request.symbol,
            Instrument.exchange == request.exchange,
            Instrument.currency == "INR",
            Mapping.provider == provider,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("A mapped INR instrument is required.")
    inst, mapping = row
    if (
        request.lots > settings.PAPER_LOTS_PER_EVENT
        or request.lots * mapping.lot_size > MAX_ABS_QUANTITY
    ):
        raise ConflictError("Requested lots exceed the paper execution capacity.")
    cutoff = min(utc_now(), request.end)
    bars = _bars(db, inst.id, provider, request, cutoff)
    if len(bars) < 2:
        raise ConflictError("At least two completed candles are required.")
    reference_id = db.scalar(
        select(Instrument.id).where(
            Instrument.exchange == request.exchange,
            Instrument.symbol == "NIFTYBEES",
            Instrument.currency == "INR",
        )
    )
    reference = _bars(db, reference_id, provider, request, cutoff) if reference_id else []
    return Inputs(
        engine_version=ENGINE_VERSION,
        instrument_id=inst.id,
        symbol=inst.symbol,
        exchange=inst.exchange,
        interval=request.interval,
        start=request.start,
        end=request.end,
        provider=provider,
        capital=request.starting_capital or settings.PORTFOLIO_STARTING_CAPITAL,
        lot_size=mapping.lot_size,
        tick_size=mapping.tick_size,
        lots=request.lots,
        costs=request.costs,
        gross_limit=settings.PAPER_MAX_EXPOSURE_INR,
        symbol_limit=settings.PAPER_MAX_SYMBOL_INR,
        loss_limit=settings.PAPER_MAX_LOSS_INR,
        position_limit=settings.PAPER_MAX_POSITIONS,
        strategies=specs,
        bars=bars,
        reference=reference,
    )


def _require(db: Session, key: UUID) -> BacktestRun:
    run = db.get(BacktestRun, key)
    if run is None:
        raise NotFoundError("Backtest not found.")
    return run


def _fingerprint(data: Inputs) -> str:
    raw = json.dumps(data.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def run_backtest(db: Session, settings: Settings, source: BacktestRequest | UUID) -> Report:
    registry = build_default_strategy_registry()
    with db.begin(), localcontext() as ctx:
        ctx.prec = 48
        if isinstance(source, UUID):
            saved = _require(db, source)
            data = Inputs.model_validate(saved.inputs)
            if data.engine_version != ENGINE_VERSION or _fingerprint(data) != saved.fingerprint:
                raise ConflictError("Replay inputs or engine version changed.")
        else:
            data = _capture(db, settings, source, registry)
        results = {}
        portfolios = []
        for name in ["cash_only", "buy_and_hold", *data.strategies]:
            strategy = registry.get(name)
            if name in data.strategies and (
                not strategy or strategy.version != data.strategies[name].version
            ):
                raise ConflictError("Saved strategy version unavailable.")
            replay = Replay(data)
            results[name] = replay.run(strategy, hold=name == "buy_and_hold")
            portfolios.append(replay)
        # Wait until all simulations finish before acquiring any write locks.
        db.add_all(portfolio.account for portfolio in portfolios)
        db.flush()
        for portfolio in portfolios:
            db.add(portfolio.position)
            db.add_all(portfolio.ledger)
        db.flush()
        baseline = results["buy_and_hold"].metrics.net_return_pct
        for result in results.values():
            result.excess_vs_hold_pct = result.metrics.net_return_pct - baseline
        record = BacktestRun(
            symbol=data.symbol,
            fingerprint=_fingerprint(data),
            inputs=data.model_dump(mode="json"),
            results={key: result.model_dump(mode="json") for key, result in results.items()},
        )
        db.add(record)
        db.flush()
        return Report.model_validate(record)


def detail(db: Session, key: UUID) -> Report:
    return Report.model_validate(_require(db, key))


def history(db: Session, limit: int, offset: int) -> list[Summary]:
    rows = db.execute(
        select(BacktestRun.id, BacktestRun.created_at, BacktestRun.symbol, BacktestRun.fingerprint)
        .order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [Summary.model_validate(row) for row in rows]


def journal(db: Session, key: UUID, name: str, after: int, limit: int) -> list[Entry]:
    report = detail(db, key)
    outcome = report.results.get(name)
    if not outcome:
        raise NotFoundError("Backtest portfolio not found.")
    rows = db.scalars(
        select(PortfolioEntry)
        .where(PortfolioEntry.account_id == outcome.account_id, PortfolioEntry.sequence > after)
        .order_by(PortfolioEntry.sequence)
        .limit(limit)
    )
    return [Entry.model_validate(row) for row in rows]
