"""Phase 2 research service: completed-candle TA, strategy evaluation & screening."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from trademind.core.errors import AppError, NotFoundError
from trademind.db.models import (
    InstrumentRecord,
    OHLCVCandleRecord,
    SignalCandidateRecord,
)
from trademind.domain.enums import CandleInterval
from trademind.research.indicators import compute_indicator_snapshot
from trademind.research.models import (
    CompletedCandleBar,
    ExplanationFactor,
    IndicatorSnapshot,
    MissingDataDetail,
    ScreenCriteria,
    ScreenMatchItem,
    SignalAction,
    SignalCandidate,
    SignalStatus,
    StrategyMetadata,
)
from trademind.research.screener import screen_symbol
from trademind.research.strategies.base import ResearchStrategy, StrategyRegistry
from trademind.research.strategies.momentum import MomentumStrategy
from trademind.research.strategies.trend_following import TrendFollowingStrategy


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC)


def build_default_strategy_registry() -> StrategyRegistry:
    """Register the Phase 2 experimental research baseline strategies."""
    return StrategyRegistry(
        [
            TrendFollowingStrategy(),
            MomentumStrategy(),
        ]
    )


def to_completed_bar(record: OHLCVCandleRecord) -> CompletedCandleBar:
    return CompletedCandleBar(
        open_time=_as_utc(record.open_time),
        close_time=_as_utc(record.close_time),
        open=Decimal(record.open),
        high=Decimal(record.high),
        low=Decimal(record.low),
        close=Decimal(record.close),
        volume=record.volume,
    )


class ResearchService:
    """Runs deterministic TA, versioned strategies, and screening on canonical DB candles."""

    def __init__(self, *, registry: StrategyRegistry | None = None) -> None:
        self._registry = registry or build_default_strategy_registry()

    def list_strategies(self) -> list[StrategyMetadata]:
        return self._registry.list_metadata()

    def _require_strategy(self, strategy_id: str) -> ResearchStrategy:
        strategy = self._registry.get(strategy_id)
        if strategy is None:
            raise NotFoundError(f"Unknown research strategy {strategy_id!r}.")
        return strategy

    def _get_instrument(
        self,
        session: Session,
        *,
        symbol: str,
        exchange: str,
    ) -> InstrumentRecord:
        inst = session.scalar(
            select(InstrumentRecord).where(
                InstrumentRecord.exchange == exchange.strip().upper(),
                InstrumentRecord.symbol == symbol.strip().upper(),
            )
        )
        if inst is None:
            raise NotFoundError(
                f"Instrument {exchange.upper()}:{symbol.upper()} not found."
            )
        return inst

    def _load_completed_bars(
        self,
        session: Session,
        *,
        instrument_id: Any,
        interval: CandleInterval,
        as_of_utc: datetime,
        lookback_limit: int = 500,
    ) -> list[CompletedCandleBar]:
        # Strictly filter close_time <= as_of_utc at query level too (defense-in-depth).
        rows = list(
            session.scalars(
                select(OHLCVCandleRecord)
                .where(
                    OHLCVCandleRecord.instrument_id == instrument_id,
                    OHLCVCandleRecord.interval == interval.value,
                    OHLCVCandleRecord.close_time <= as_of_utc,
                )
                .order_by(desc(OHLCVCandleRecord.open_time))
                .limit(lookback_limit)
            )
        )
        rows.reverse()
        return [to_completed_bar(r) for r in rows]

    def _load_benchmark_bars(
        self,
        session: Session,
        *,
        benchmark_symbol: str | None,
        exchange: str,
        interval: CandleInterval,
        as_of_utc: datetime,
    ) -> list[CompletedCandleBar] | None:
        if not benchmark_symbol:
            return None
        bench_inst = session.scalar(
            select(InstrumentRecord).where(
                InstrumentRecord.exchange == exchange.strip().upper(),
                InstrumentRecord.symbol == benchmark_symbol.strip().upper(),
            )
        )
        if bench_inst is None:
            return None
        return self._load_completed_bars(
            session,
            instrument_id=bench_inst.id,
            interval=interval,
            as_of_utc=as_of_utc,
        )

    def compute_indicators(
        self,
        session: Session,
        *,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        as_of_utc: datetime | None = None,
        benchmark_symbol: str | None = "NIFTYBEES",
    ) -> IndicatorSnapshot:
        cutoff = _as_utc(as_of_utc) if as_of_utc is not None else _utc_now()
        inst = self._get_instrument(session, symbol=symbol, exchange=exchange)
        bars = self._load_completed_bars(
            session,
            instrument_id=inst.id,
            interval=interval,
            as_of_utc=cutoff,
        )
        bench_bars = self._load_benchmark_bars(
            session,
            benchmark_symbol=benchmark_symbol,
            exchange=exchange,
            interval=interval,
            as_of_utc=cutoff,
        )
        return compute_indicator_snapshot(
            symbol=inst.symbol,
            exchange=inst.exchange,
            interval=interval,
            candles=bars,
            as_of_utc=cutoff,
            benchmark_candles=bench_bars,
            benchmark_symbol=(benchmark_symbol or "NIFTYBEES").upper(),
        )

    def evaluate_strategy(
        self,
        session: Session,
        *,
        strategy_id: str,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        as_of_utc: datetime | None = None,
        params: dict[str, Any] | None = None,
        benchmark_symbol: str | None = "NIFTYBEES",
        persist: bool = True,
    ) -> SignalCandidate:
        strategy = self._require_strategy(strategy_id)
        try:
            parsed_params = strategy.parse_params(params)
        except Exception as exc:
            raise AppError(
                code="INVALID_STRATEGY_PARAMS",
                message=f"Invalid parameters for strategy {strategy_id!r}: {exc}",
                status_code=422,
            ) from exc

        cutoff = _as_utc(as_of_utc) if as_of_utc is not None else _utc_now()
        inst = self._get_instrument(session, symbol=symbol, exchange=exchange)
        bars = self._load_completed_bars(
            session,
            instrument_id=inst.id,
            interval=interval,
            as_of_utc=cutoff,
        )
        bench_bars = self._load_benchmark_bars(
            session,
            benchmark_symbol=benchmark_symbol,
            exchange=exchange,
            interval=interval,
            as_of_utc=cutoff,
        )
        candidate = strategy.evaluate(
            symbol=inst.symbol,
            exchange=inst.exchange,
            interval=interval,
            candles=bars,
            as_of_utc=cutoff,
            params=parsed_params,
            benchmark_candles=bench_bars,
            benchmark_symbol=(benchmark_symbol or "NIFTYBEES").upper(),
        )

        if not persist:
            return candidate

        record_id = uuid4()
        record = SignalCandidateRecord(
            id=record_id,
            instrument_id=inst.id,
            interval=candidate.interval.value,
            strategy_id=candidate.strategy_id,
            strategy_version=candidate.strategy_version,
            config_hash=candidate.config_hash,
            is_experimental=True,
            action=candidate.action.value,
            status=candidate.status.value,
            confidence=candidate.confidence,
            summary=candidate.summary[:1000],
            factors=[f.model_dump(mode="json") for f in candidate.factors],
            missing_data=[m.model_dump(mode="json") for m in candidate.missing_data],
            indicators=candidate.indicators.model_dump(mode="json"),
            reference_close=candidate.reference_close,
            atr_at_signal=candidate.atr_at_signal,
            as_of_time=candidate.as_of_utc,
            candle_open_time=candidate.candle_open_time,
            candle_close_time=candidate.candle_close_time,
            expires_at=candidate.expires_at,
            created_at=_utc_now(),
        )
        session.add(record)
        session.commit()
        return candidate.model_copy(update={"id": record_id})

    def list_signals(
        self,
        session: Session,
        *,
        symbol: str | None = None,
        strategy_id: str | None = None,
        action: SignalAction | None = None,
        include_expired: bool = True,
        as_of_utc: datetime | None = None,
        limit: int = 50,
    ) -> list[SignalCandidate]:
        now = _as_utc(as_of_utc) if as_of_utc is not None else _utc_now()
        stmt = (
            select(SignalCandidateRecord, InstrumentRecord)
            .join(InstrumentRecord, SignalCandidateRecord.instrument_id == InstrumentRecord.id)
            .order_by(
                desc(SignalCandidateRecord.as_of_time),
                desc(SignalCandidateRecord.created_at),
            )
        )
        if symbol:
            stmt = stmt.where(InstrumentRecord.symbol == symbol.strip().upper())
        if strategy_id:
            stmt = stmt.where(SignalCandidateRecord.strategy_id == strategy_id.strip())
        if action:
            stmt = stmt.where(SignalCandidateRecord.action == action.value)

        rows = list(session.execute(stmt.limit(limit)).all())
        results: list[SignalCandidate] = []
        for rec, inst in rows:
            status = SignalStatus(rec.status)
            if (
                status == SignalStatus.ACTIVE
                and rec.expires_at is not None
                and now > _as_utc(rec.expires_at)
            ):
                status = SignalStatus.EXPIRED
            if not include_expired and status == SignalStatus.EXPIRED:
                continue

            results.append(
                SignalCandidate(
                    id=rec.id,
                    symbol=inst.symbol,
                    exchange=inst.exchange,
                    interval=CandleInterval(rec.interval),
                    strategy_id=rec.strategy_id,
                    strategy_version=rec.strategy_version,
                    config_hash=rec.config_hash,
                    action=SignalAction(rec.action),
                    status=status,
                    confidence=Decimal(rec.confidence),
                    summary=rec.summary,
                    factors=[ExplanationFactor.model_validate(f) for f in rec.factors],
                    missing_data=[MissingDataDetail.model_validate(m) for m in rec.missing_data],
                    as_of_utc=_as_utc(rec.as_of_time),
                    candle_open_time=(
                        _as_utc(rec.candle_open_time) if rec.candle_open_time else None
                    ),
                    candle_close_time=(
                        _as_utc(rec.candle_close_time) if rec.candle_close_time else None
                    ),
                    expires_at=_as_utc(rec.expires_at) if rec.expires_at else None,
                    reference_close=(
                        Decimal(rec.reference_close) if rec.reference_close is not None else None
                    ),
                    atr_at_signal=(
                        Decimal(rec.atr_at_signal) if rec.atr_at_signal is not None else None
                    ),
                    indicators=IndicatorSnapshot.model_validate(rec.indicators),
                )
            )
        return results

    def screen_stocks(
        self,
        session: Session,
        *,
        exchange: str = "NSE",
        interval: CandleInterval = CandleInterval.ONE_DAY,
        criteria: ScreenCriteria,
        symbols: list[str] | None = None,
        as_of_utc: datetime | None = None,
        benchmark_symbol: str | None = "NIFTYBEES",
        strategy_id: str | None = None,
        strategy_params: dict[str, Any] | None = None,
        limit: int = 100,
    ) -> tuple[list[ScreenMatchItem], list[ScreenMatchItem], int]:
        cutoff = _as_utc(as_of_utc) if as_of_utc is not None else _utc_now()
        strategy: ResearchStrategy | None = None
        if strategy_id is not None:
            strategy = self._require_strategy(strategy_id)
            try:
                strategy.parse_params(strategy_params)
            except Exception as exc:
                raise AppError(
                    code="INVALID_STRATEGY_PARAMS",
                    message=f"Invalid parameters for strategy {strategy_id!r}: {exc}",
                    status_code=422,
                ) from exc

        stmt = select(InstrumentRecord).where(InstrumentRecord.exchange == exchange.strip().upper())
        if symbols:
            normalized = [s.strip().upper() for s in symbols if s.strip()]
            stmt = stmt.where(InstrumentRecord.symbol.in_(normalized))
        instruments = list(session.scalars(stmt.order_by(InstrumentRecord.symbol).limit(limit)))

        bench_bars = self._load_benchmark_bars(
            session,
            benchmark_symbol=benchmark_symbol,
            exchange=exchange,
            interval=interval,
            as_of_utc=cutoff,
        )

        matched: list[ScreenMatchItem] = []
        skipped: list[ScreenMatchItem] = []
        for inst in instruments:
            bars = self._load_completed_bars(
                session,
                instrument_id=inst.id,
                interval=interval,
                as_of_utc=cutoff,
            )
            item = screen_symbol(
                symbol=inst.symbol,
                exchange=inst.exchange,
                interval=interval,
                candles=bars,
                as_of_utc=cutoff,
                criteria=criteria,
                benchmark_candles=bench_bars,
                benchmark_symbol=(benchmark_symbol or "NIFTYBEES").upper(),
                strategy=strategy,
                strategy_params=strategy_params,
            )
            if item.skipped:
                skipped.append(item)
            elif item.matched:
                matched.append(item)

        matched.sort(key=lambda r: (-r.score, r.symbol))
        return matched, skipped, len(instruments)
