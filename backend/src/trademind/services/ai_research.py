"""Build point-in-time evidence and assess agreement without submitting orders."""

from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from trademind.ai.contracts import (
    Decision,
    Evidence,
    Publication,
    ResearchRequest,
    Snapshot,
)
from trademind.ai.gateway import Gateway
from trademind.core.config import Settings
from trademind.core.errors import AppError, ConflictError, NotFoundError
from trademind.db.base import utc_now
from trademind.db.models import InstrumentRecord as Instrument
from trademind.db.models import OHLCVCandleRecord as Candle
from trademind.domain.enums import CandleInterval, OrderSide, OrderType
from trademind.domain.orders import OrderRequest
from trademind.market_data.calendar import IST, NSE_SESSION_CLOSE, NSE_SESSION_OPEN
from trademind.market_data.provider import INTERVAL_DURATION_MINUTES
from trademind.research.models import CompletedCandleBar, SignalCandidate, SignalStatus
from trademind.services.orders import OrderManagementSystem
from trademind.services.research import build_default_strategy_registry, to_completed_bar

PUBLICATIONS = TypeAdapter(list[Publication])


def _evidence(
    settings: Settings, request: ResearchRequest, now: datetime
) -> dict[str, list[Evidence]]:
    groups: dict[str, list[Evidence]] = {"fundamental": [], "news": [], "disclosure": []}
    if not settings.AI_EVIDENCE_FILE:
        return groups
    path = Path(settings.AI_EVIDENCE_FILE)
    if not path.is_file():
        raise ValueError("Unavailable evidence file.")
    with path.open("rb") as file:
        raw = file.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Evidence limit exceeded.")
    rows = PUBLICATIONS.validate_json(raw, strict=True)
    if len(rows) > 1000:
        raise ValueError("Too many publications.")
    seen = {"technical"}
    for item in sorted(rows, key=lambda row: row.published_at, reverse=True):
        if (
            item.symbol != request.symbol
            or item.exchange != request.exchange
            or item.published_at > now
            or settings.AI_PROVIDER not in item.allowed_providers
        ):
            continue
        if item.id in seen:
            raise ValueError("Ambiguous evidence ID.")
        seen.add(item.id)
        group = groups[item.kind]
        if len(group) < 5:
            group.append(
                Evidence(
                    id=item.id, source=item.source, text=item.text, published_at=item.published_at
                )
            )
    return groups


def _technical(
    db: Session, settings: Settings, request: ResearchRequest, now: datetime
) -> tuple[SignalCandidate, Instrument]:
    strategy = build_default_strategy_registry().get(request.strategy_id)
    if not strategy:
        raise NotFoundError("Unknown research strategy.")
    instrument = db.scalar(
        select(Instrument).where(
            Instrument.symbol == request.symbol,
            Instrument.exchange == request.exchange,
            Instrument.is_active.is_(True),
            Instrument.currency == "INR",
        )
    )
    if not instrument:
        raise NotFoundError("Active INR instrument required.")
    rows = db.scalars(
        select(Candle)
        .where(
            Candle.instrument_id == instrument.id,
            Candle.provider == settings.MARKET_DATA_PROVIDER.value,
            Candle.interval == request.interval,
            Candle.close_time <= now,
            Candle.ingested_at <= now,
        )
        .order_by(Candle.open_time.desc())
        .limit(500)
    )
    bars: list[CompletedCandleBar] = []
    for row in rows:
        bar = to_completed_bar(row)
        local = bar.open_time.astimezone(IST)
        if (
            request.interval == CandleInterval.ONE_DAY
            and request.exchange == "NSE"
            and local.time() == time.min
        ):
            bar = bar.model_copy(
                update={
                    "open_time": datetime.combine(local.date(), NSE_SESSION_OPEN, IST).astimezone(
                        UTC
                    ),
                    "close_time": datetime.combine(local.date(), NSE_SESSION_CLOSE, IST).astimezone(
                        UTC
                    ),
                }
            )
        if bar.close_time > now:
            continue
        if (
            bar.close_time - bar.open_time
            != timedelta(minutes=INTERVAL_DURATION_MINUTES[request.interval])
            or (bars and bars[-1].open_time < bar.close_time)
            or not bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
        ):
            raise ConflictError("Invalid technical history.")
        bars.append(bar)
    bars.reverse()
    signal = strategy.evaluate(
        symbol=request.symbol,
        exchange=request.exchange,
        interval=request.interval,
        candles=bars,
        as_of_utc=now,
    )
    return signal, instrument


def evaluate(
    db: Session, settings: Settings, gateway: Gateway, request: ResearchRequest
) -> Decision:
    now = utc_now()
    with db.begin():
        signal, instrument = _technical(db, settings, request, now)
        key = instrument.id
    error = None
    try:
        groups = _evidence(settings, request, now)
    except (OSError, ValueError, OverflowError):
        error = "EVIDENCE_UNAVAILABLE"
        groups = {"fundamental": [], "news": [], "disclosure": []}
    snapshot = Snapshot(
        as_of=now,
        technical=signal.indicators,
        market_data_provider=settings.MARKET_DATA_PROVIDER.value,
        fundamentals=groups["fundamental"],
        news=groups["news"],
        disclosures=groups["disclosure"],
    )
    decision = Decision(
        reason=error or "INSUFFICIENT_DATA",
        provider=gateway.provider.name,
        model=gateway.provider.model,
        strategy_id=signal.strategy_id,
        strategy_version=signal.strategy_version,
        strategy_action=signal.action.value,
        quantity=request.quantity,
        strategy_config_hash=signal.config_hash,
        snapshot=snapshot,
    )
    if signal.status == SignalStatus.EXPIRED and not error:
        decision.reason = "EXPIRED"
    if error or signal.status != SignalStatus.ACTIVE or not signal.expires_at:
        return decision
    if gateway.provider.name != settings.AI_PROVIDER:
        decision.reason = "PROVIDER_MISMATCH"
        return decision
    assessment, decision.cached, decision.reason = gateway.assess(db, settings, snapshot)
    if not assessment:
        return decision
    decision.assessment = assessment
    decision.expires_at = min(signal.expires_at, assessment.expires_at)
    if decision.expires_at <= utc_now():
        decision.reason = "EXPIRED"
    elif assessment.action == "HOLD" or signal.action != assessment.action:
        decision.reason = "NO_AGREEMENT"
    elif assessment.uncertainty > 0.30:
        decision.reason = "UNCERTAIN"
    else:
        proposal = OrderRequest(
            client_order_id=f"preview-{uuid4()}",
            instrument_id=key,
            side=OrderSide(assessment.action),
            order_type=OrderType.MARKET,
            quantity=request.quantity,
            expires_at=decision.expires_at,
        )
        try:
            OrderManagementSystem(db, settings).preview(proposal)
        except AppError as exc:
            decision.risk_status = "REJECTED"
            decision.reason = exc.message
        else:
            decision.risk_status = "PASSED"
            decision.reason = "AGREEMENT"
            decision.action = assessment.action
    return decision
