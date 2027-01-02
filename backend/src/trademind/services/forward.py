"""Prospective, paired, one-lot PAPER observations. No broker or OMS writes."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trademind.core.config import Settings
from trademind.core.errors import ConflictError, NotFoundError
from trademind.db.base import utc_now
from trademind.db.models import (
    ForwardRun,
    ForwardSession,
    InstrumentProviderMappingRecord,
    InstrumentRecord,
    MarketQuoteRecord,
)
from trademind.domain.money import MoneyAmount
from trademind.market_data.calendar import (
    IST,
    NSE_SESSION_CLOSE,
    NSE_SESSION_OPEN,
    NSEMarketCalendar,
)
from trademind.services.paper_execution import PaperExecutionAdapter
from trademind.services.portfolio import rounded

Version = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,95}$")]
Action = Literal["BUY", "SELL", "HOLD", "ERROR"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Experiment(Contract):
    instrument_id: UUID
    days: int = Field(strict=True, ge=60, le=90)
    capital: MoneyAmount = Field(gt=0)
    rule: Version
    ai: Version
    ml: Version | None = None
    max_drawdown_pct: MoneyAmount = Field(gt=0, le=100)
    min_reliability_pct: MoneyAmount = Field(gt=0, le=100)
    min_closed_trades: int = Field(strict=True, ge=1, le=45)


class Plan(Experiment):
    start: datetime
    end: datetime
    sessions: list[date]
    symbol: str
    tick: Decimal
    lot: int
    execution: PaperExecutionAdapter
    max_age_seconds: int


class Decision(Contract):
    version: Version
    action: Action
    reason: str = Field(min_length=1, max_length=300, pattern=r"\S")


class Batch(Contract):
    quote_id: UUID
    rule: Decision
    ai: Decision
    ml: Decision | None = None


class Entry(Contract):
    cash: Decimal
    units: int = 0
    equity: Decimal
    pending: Action | None = None
    rejection: str | None = None
    previous_order: str | None = None
    fill_price: Decimal | None = None
    fee: Decimal = Decimal(0)
    price_impact: Decimal = Decimal(0)
    reliable: bool = True


class Observation(Contract):
    at: datetime
    source: datetime
    fetched: datetime
    mark: Decimal
    condition: str
    inputs: Batch
    accounts: dict[str, Entry]


def create(db: Session, settings: Settings, request: Experiment) -> UUID:
    instrument = db.get(InstrumentRecord, request.instrument_id)
    if (
        not instrument
        or not instrument.is_active
        or instrument.exchange != "NSE"
        or instrument.currency != "INR"
    ):
        raise NotFoundError("Active NSE INR instrument required.")
    mapping = db.scalar(
        select(InstrumentProviderMappingRecord).where(
            InstrumentProviderMappingRecord.instrument_id == instrument.id,
            InstrumentProviderMappingRecord.provider == "angel_one",
        )
    )
    if not mapping:
        raise NotFoundError("Angel One instrument mapping required.")
    calendar = NSEMarketCalendar(holidays_file=settings.NSE_HOLIDAYS_FILE)
    now = utc_now()
    # Use full IST days so late-day enrollment never penalizes coverage.
    first = now.astimezone(IST).date() + timedelta(days=1)
    start = datetime.combine(first, datetime.min.time(), IST)
    end = start + timedelta(days=request.days)
    sessions = calendar.trading_days_between(first, end.date() - timedelta(days=1))
    if len(sessions) < 2 * request.min_closed_trades + 1:
        raise ConflictError("Insufficient sessions for requested closed trades.")
    plan = Plan(
        **request.model_dump(),
        start=start,
        end=end,
        sessions=sessions,
        symbol=instrument.symbol,
        tick=mapping.tick_size,
        lot=mapping.lot_size,
        execution=PaperExecutionAdapter(
            settings.PAPER_FEE_BPS, settings.PAPER_SPREAD_BPS, settings.PAPER_SLIPPAGE_BPS, 1
        ),
        max_age_seconds=settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS,
    )
    run = ForwardRun(instrument_id=instrument.id, plan=plan.model_dump_json())
    db.add(run)
    db.commit()
    return run.id


def history(db: Session, key: UUID) -> tuple[Plan, list[Observation]]:
    run = db.get(ForwardRun, key)
    if not run:
        raise NotFoundError("Unknown forward test.")
    rows = db.scalars(
        select(ForwardSession.journal)
        .where(ForwardSession.run_id == key)
        .order_by(ForwardSession.session_day)
        .limit(90)
    )
    return Plan.model_validate_json(run.plan), [
        Observation.model_validate_json(row) for row in rows
    ]


def advance(
    plan: Plan,
    prior: Entry | None,
    mark: Decimal,
    decision: Decision,
    agreement: Decision | None,
    consecutive: bool,
    last: bool,
) -> Entry:
    entry = Entry(
        cash=prior.cash if prior else plan.capital,
        units=prior.units if prior else 0,
        equity=plan.capital,
    )
    if prior and prior.pending:
        buy = prior.pending == "BUY"
        price = plan.execution.price(mark, plan.tick, buy)
        fee = plan.execution.fee(price, Decimal(plan.lot), plan.lot)
        if not consecutive:
            entry.previous_order = "EXPIRED_MISSED_SESSION"
        elif price <= 0 or (buy and price * plan.lot + fee > entry.cash):
            entry.previous_order = "REJECTED_PRICE_OR_CASH"
        else:
            entry.previous_order = prior.pending
            entry.fill_price = price
            entry.fee = fee
            entry.price_impact = abs(price - mark) * plan.lot
            delta = plan.lot if buy else -plan.lot
            entry.units += delta
            entry.cash -= delta * price + fee
    entry.equity = entry.cash + mark * entry.units
    action = decision.action
    if action == "ERROR" or (agreement and agreement.action == "ERROR"):
        entry.reliable = False
        entry.rejection = "PRODUCER_ERROR"
    elif agreement and agreement.action != action:
        entry.rejection = "NO_AGREEMENT"
    elif action != "HOLD":
        if last:
            entry.rejection = "END_OF_WINDOW"
        elif (action == "BUY") == bool(entry.units):
            entry.rejection = "POSITION_LIMIT" if entry.units else "NO_POSITION"
        else:
            entry.pending = action
    return entry


def observe(db: Session, key: UUID, batch: Batch) -> Observation:
    plan, rows = history(db, key)
    now = utc_now()
    day = now.astimezone(IST).date()
    prior = rows[-1] if rows else None
    if day not in plan.sessions or (prior and prior.at.astimezone(IST).date() >= day):
        raise ConflictError("Outside test sessions or already recorded.")
    if (batch.rule.version, batch.ai.version, batch.ml.version if batch.ml else None) != (
        plan.rule,
        plan.ai,
        plan.ml,
    ):
        raise ConflictError("Strategy versions must match enrollment.")
    quote = db.scalar(
        select(MarketQuoteRecord)
        .where(
            MarketQuoteRecord.instrument_id == plan.instrument_id,
            MarketQuoteRecord.provider == "angel_one",
            MarketQuoteRecord.fetched_at <= now,
        )
        .order_by(MarketQuoteRecord.fetched_at.desc(), MarketQuoteRecord.id.desc())
        .limit(1)
    )
    if not quote or quote.id != batch.quote_id or quote.is_stale or not quote.source_timestamp:
        raise ConflictError("Latest fresh Angel One quote required.")
    source = (
        quote.source_timestamp.replace(tzinfo=UTC)
        if quote.source_timestamp.tzinfo is None
        else quote.source_timestamp
    )
    fetched = (
        quote.fetched_at.replace(tzinfo=UTC)
        if quote.fetched_at.tzinfo is None
        else quote.fetched_at
    )
    if not (
        datetime.combine(day, NSE_SESSION_OPEN, IST)
        <= source
        <= fetched
        <= now
        < datetime.combine(day, NSE_SESSION_CLOSE, IST)
        and now - source <= timedelta(seconds=plan.max_age_seconds)
    ):
        raise ConflictError("Quote outside current freshness or market window.")
    index = plan.sessions.index(day)
    consecutive = bool(prior and prior.at.astimezone(IST).date() == plan.sessions[index - 1])
    mark = quote.ltp
    condition = "INITIAL"
    if prior:
        condition = "UP" if mark > prior.mark else "DOWN" if mark < prior.mark else "FLAT"
    accounts = {}
    for name, signal, agreement in [
        ("rule", batch.rule, None),
        ("rule_ai", batch.rule, batch.ai),
        ("ml", batch.ml, None),
    ]:
        if signal:
            accounts[name] = advance(
                plan,
                prior.accounts[name] if prior else None,
                mark,
                signal,
                agreement,
                consecutive,
                day == plan.sessions[-1],
            )
    row = Observation(
        at=now,
        source=source,
        fetched=fetched,
        mark=mark,
        condition=condition,
        inputs=batch,
        accounts=accounts,
    )
    db.add(ForwardSession(run_id=key, session_day=day.isoformat(), journal=row.model_dump_json()))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Session already recorded.") from exc
    return row


class Condition(Contract):
    observations: int = 0
    net_pnl: Decimal = Decimal(0)
    costs: Decimal = Decimal(0)


class Metrics(Contract):
    equity: Decimal
    net_return_pct: Decimal
    max_drawdown_pct: Decimal
    reliability_pct: Decimal | None
    costs: Decimal
    closed_trades: int
    by_condition: dict[str, Condition]
    blockers: list[str]
    review: Literal["BLOCKED", "MANUAL_REVIEW"]


class Report(Contract):
    mode: Literal["PAPER"] = "PAPER"
    plan: Plan
    expected_sessions: int
    observed_sessions: int
    strategies: dict[str, Metrics]


def report(db: Session, key: UUID) -> Report:
    plan, rows = history(db, key)
    now = utc_now()
    expected = sum(datetime.combine(day, NSE_SESSION_CLOSE, IST) <= now for day in plan.sessions)
    if rows and now < datetime.combine(rows[-1].at.astimezone(IST).date(), NSE_SESSION_CLOSE, IST):
        expected += 1
    strategies = {}
    for name in ["rule", "rule_ai", "ml"] if plan.ml else ["rule", "rule_ai"]:
        peak = equity = plan.capital
        drawdown = costs = Decimal(0)
        closed = valid = 0
        groups: dict[str, Condition] = {}
        for row in rows:
            entry = row.accounts[name]
            group = groups.setdefault(row.condition, Condition())
            group.observations += 1
            group.net_pnl += entry.equity - equity
            group.costs += entry.fee + entry.price_impact
            costs += entry.fee + entry.price_impact
            valid += int(entry.reliable)
            closed += int(entry.previous_order == "SELL")
            equity = entry.equity
            peak = max(peak, equity)
            drawdown = max(drawdown, 100 * (peak - equity) / peak)
        reliability = Decimal(valid * 100) / expected if expected else None
        blockers = []
        if now < plan.end:
            blockers.append("WINDOW_OPEN")
        if reliability is None or reliability < plan.min_reliability_pct:
            blockers.append("RELIABILITY")
        if closed < plan.min_closed_trades:
            blockers.append("TRADE_COUNT")
        if equity <= plan.capital:
            blockers.append("NONPOSITIVE_RETURN")
        if drawdown > plan.max_drawdown_pct:
            blockers.append("DRAWDOWN")
        strategies[name] = Metrics(
            equity=equity,
            net_return_pct=rounded(100 * (equity - plan.capital) / plan.capital),
            max_drawdown_pct=rounded(drawdown),
            reliability_pct=rounded(reliability) if reliability is not None else None,
            costs=costs,
            closed_trades=closed,
            by_condition=groups,
            blockers=blockers,
            review="BLOCKED" if blockers else "MANUAL_REVIEW",
        )
    return Report(
        plan=plan, expected_sessions=expected, observed_sessions=len(rows), strategies=strategies
    )
