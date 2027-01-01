"""Market-data orchestration, persistence, deduplication, and freshness service."""

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import desc, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trademind.core.config import Settings
from trademind.core.errors import AppError, MarketDataProviderError, NotFoundError
from trademind.core.logging import redact_text
from trademind.db.models import (
    InstrumentProviderMappingRecord,
    InstrumentRecord,
    MarketDataSyncRunRecord,
    MarketQuoteRecord,
    OHLCVCandleRecord,
)
from trademind.domain.enums import CandleInterval, SyncStatus, SyncType
from trademind.market_data.calendar import NSEMarketCalendar
from trademind.market_data.provider import (
    MarketDataProvider,
    SymbolMappingRequest,
)
from trademind.market_data.validation import (
    evaluate_candle_freshness,
    evaluate_quote_freshness,
    validate_and_deduplicate_candles,
    validate_quotes,
)

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC)


def _build_upsert_stmt(session: Session, model: type[object], values: dict[str, object]) -> object:
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        return pg_insert(model).values(**values)
    return sqlite_insert(model).values(**values)


class MarketDataService:
    """Coordinates read-only providers, validation, NSE calendar, and canonical DB storage."""

    def __init__(
        self,
        *,
        provider: MarketDataProvider,
        calendar: NSEMarketCalendar,
        settings: Settings,
    ) -> None:
        self._provider = provider
        self._calendar = calendar
        self._settings = settings

    def _record_sync_start(
        self,
        session: Session,
        *,
        sync_type: SyncType,
        symbol: str | None = None,
        interval: CandleInterval | None = None,
    ) -> MarketDataSyncRunRecord:
        run = MarketDataSyncRunRecord(
            id=uuid4(),
            provider=self._provider.name.value,
            sync_type=sync_type.value,
            status=SyncStatus.RUNNING.value,
            symbol=symbol.upper() if symbol else None,
            interval=interval.value if interval else None,
            started_at=_utc_now(),
        )
        session.add(run)
        session.commit()
        return run

    def _record_sync_finish(
        self,
        session: Session,
        run: MarketDataSyncRunRecord,
        *,
        status: SyncStatus,
        fetched_count: int = 0,
        inserted_count: int = 0,
        updated_count: int = 0,
        duplicate_count: int = 0,
        rejected_count: int = 0,
        error_message: str | None = None,
    ) -> MarketDataSyncRunRecord:
        run.status = status.value
        run.fetched_count = fetched_count
        run.inserted_count = inserted_count
        run.updated_count = updated_count
        run.duplicate_count = duplicate_count
        run.rejected_count = rejected_count
        run.error_message = redact_text(error_message)[:500] if error_message else None
        run.finished_at = _utc_now()
        session.commit()
        return run

    def get_status(self, session: Session) -> dict[str, object]:
        """Return active provider metadata, NSE session status, and DB row counts."""
        inst_count = session.scalar(select(func.count()).select_from(InstrumentRecord)) or 0
        map_count = (
            session.scalar(select(func.count()).select_from(InstrumentProviderMappingRecord)) or 0
        )
        candle_count = session.scalar(select(func.count()).select_from(OHLCVCandleRecord)) or 0
        quote_count = session.scalar(select(func.count()).select_from(MarketQuoteRecord)) or 0
        session_info = self._calendar.session_status()
        return {
            "provider": self._provider.get_metadata(),
            "nse_session": session_info,
            "counts": {
                "instruments": int(inst_count),
                "provider_mappings": int(map_count),
                "candles": int(candle_count),
                "quotes": int(quote_count),
            },
        }

    def sync_instruments(self, session: Session, *, exchange: str = "NSE") -> dict[str, object]:
        """Discover instruments from the active provider and upsert canonical mappings."""
        target_exchange = exchange.strip().upper()
        run = self._record_sync_start(session, sync_type=SyncType.INSTRUMENTS)
        try:
            discovered = self._provider.discover_instruments(exchange=target_exchange)
        except MarketDataProviderError as exc:
            self._record_sync_finish(
                session,
                run,
                status=SyncStatus.FAILED,
                error_message=exc.message,
            )
            raise

        now = _utc_now()
        inserted = 0
        updated = 0
        duplicates = 0

        for item in discovered:
            existing_inst = session.scalar(
                select(InstrumentRecord).where(
                    InstrumentRecord.exchange == item.exchange,
                    InstrumentRecord.symbol == item.symbol,
                )
            )
            if existing_inst is None:
                existing_inst = InstrumentRecord(
                    id=uuid4(),
                    symbol=item.symbol,
                    exchange=item.exchange,
                    name=item.name,
                    asset_class=item.asset_class.value,
                    currency=item.currency.value,
                    is_active=item.is_active,
                    created_at=now,
                )
                session.add(existing_inst)
                session.flush()
                inserted += 1
            else:
                changed = False
                if existing_inst.name != item.name:
                    existing_inst.name = item.name
                    changed = True
                if existing_inst.asset_class != item.asset_class.value:
                    existing_inst.asset_class = item.asset_class.value
                    changed = True
                if existing_inst.is_active != item.is_active:
                    existing_inst.is_active = item.is_active
                    changed = True
                if changed:
                    updated += 1
                else:
                    duplicates += 1

            existing_mapping = session.scalar(
                select(InstrumentProviderMappingRecord).where(
                    InstrumentProviderMappingRecord.provider == item.provider.value,
                    InstrumentProviderMappingRecord.instrument_id == existing_inst.id,
                )
            )
            if existing_mapping is None:
                session.add(
                    InstrumentProviderMappingRecord(
                        id=uuid4(),
                        instrument_id=existing_inst.id,
                        provider=item.provider.value,
                        exchange_segment=item.exchange_segment,
                        provider_token=item.provider_token,
                        trading_symbol=item.trading_symbol,
                        lot_size=item.lot_size,
                        tick_size=item.tick_size,
                        synced_at=now,
                    )
                )
            else:
                existing_mapping.exchange_segment = item.exchange_segment
                existing_mapping.provider_token = item.provider_token
                existing_mapping.trading_symbol = item.trading_symbol
                existing_mapping.lot_size = item.lot_size
                existing_mapping.tick_size = item.tick_size
                existing_mapping.synced_at = now

        session.commit()
        self._record_sync_finish(
            session,
            run,
            status=SyncStatus.SUCCEEDED,
            fetched_count=len(discovered),
            inserted_count=inserted,
            updated_count=updated,
            duplicate_count=duplicates,
        )
        return {
            "sync_run_id": run.id,
            "provider": self._provider.name.value,
            "exchange": target_exchange,
            "fetched_count": len(discovered),
            "inserted_count": inserted,
            "updated_count": updated,
            "unchanged_count": duplicates,
        }

    def list_instruments(
        self,
        session: Session,
        *,
        exchange: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[tuple[InstrumentRecord, InstrumentProviderMappingRecord | None]], int]:
        """Return paginated canonical instruments joined with active provider mapping."""
        stmt = select(InstrumentRecord)
        count_stmt = select(func.count()).select_from(InstrumentRecord)

        if exchange:
            exch_upper = exchange.strip().upper()
            stmt = stmt.where(InstrumentRecord.exchange == exch_upper)
            count_stmt = count_stmt.where(InstrumentRecord.exchange == exch_upper)
        if query:
            pattern = f"%{query.strip().upper()}%"
            filter_expr = InstrumentRecord.symbol.ilike(pattern) | InstrumentRecord.name.ilike(
                pattern
            )
            stmt = stmt.where(filter_expr)
            count_stmt = count_stmt.where(filter_expr)

        total = int(session.scalar(count_stmt) or 0)
        rows = list(
            session.scalars(
                stmt.order_by(InstrumentRecord.exchange, InstrumentRecord.symbol)
                .limit(limit)
                .offset(offset)
            )
        )
        if not rows:
            return [], total

        inst_ids = [row.id for row in rows]
        mappings = {
            m.instrument_id: m
            for m in session.scalars(
                select(InstrumentProviderMappingRecord).where(
                    InstrumentProviderMappingRecord.provider == self._provider.name.value,
                    InstrumentProviderMappingRecord.instrument_id.in_(inst_ids),
                )
            )
        }
        return [(row, mappings.get(row.id)) for row in rows], total

    def get_instrument_mapping(
        self,
        session: Session,
        *,
        symbol: str,
        exchange: str = "NSE",
    ) -> tuple[InstrumentRecord, list[InstrumentProviderMappingRecord]]:
        """Look up a canonical instrument and all of its provider token mappings."""
        inst = session.scalar(
            select(InstrumentRecord).where(
                InstrumentRecord.exchange == exchange.strip().upper(),
                InstrumentRecord.symbol == symbol.strip().upper(),
            )
        )
        if inst is None:
            raise NotFoundError(
                f"Instrument {exchange.upper()}:{symbol.upper()} not found. "
                "Run instrument sync first."
            )
        mappings = list(
            session.scalars(
                select(InstrumentProviderMappingRecord)
                .where(InstrumentProviderMappingRecord.instrument_id == inst.id)
                .order_by(InstrumentProviderMappingRecord.provider)
            )
        )
        return inst, mappings

    def _require_active_mapping(
        self,
        session: Session,
        *,
        symbol: str,
        exchange: str,
    ) -> tuple[InstrumentRecord, SymbolMappingRequest]:
        inst, mappings = self.get_instrument_mapping(session, symbol=symbol, exchange=exchange)
        active = next(
            (m for m in mappings if m.provider == self._provider.name.value),
            None,
        )
        if active is None:
            raise NotFoundError(
                f"No {self._provider.name.value!r} token mapping for "
                f"{inst.exchange}:{inst.symbol}. Run instrument sync first."
            )
        return inst, SymbolMappingRequest(
            symbol=inst.symbol,
            exchange=inst.exchange,
            exchange_segment=active.exchange_segment,
            provider_token=active.provider_token,
            trading_symbol=active.trading_symbol,
        )

    def sync_historical_candles(
        self,
        session: Session,
        *,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        start_utc: datetime,
        end_utc: datetime,
    ) -> dict[str, object]:
        """Fetch, validate, deduplicate, and upsert canonical OHLCV candles."""
        start = _as_utc(start_utc)
        end = _as_utc(end_utc)
        if end < start:
            raise AppError(
                code="INVALID_DATE_RANGE",
                message="end must be on or after start.",
                status_code=422,
            )

        inst, mapping_req = self._require_active_mapping(
            session,
            symbol=symbol,
            exchange=exchange,
        )
        run = self._record_sync_start(
            session,
            sync_type=SyncType.CANDLES,
            symbol=inst.symbol,
            interval=interval,
        )
        try:
            raw_candles = self._provider.fetch_historical_candles(
                mapping_req,
                interval=interval,
                start_utc=start,
                end_utc=end,
            )
        except MarketDataProviderError as exc:
            self._record_sync_finish(
                session,
                run,
                status=SyncStatus.FAILED,
                error_message=exc.message,
            )
            raise

        validation = validate_and_deduplicate_candles(raw_candles)
        now = _utc_now()
        inserted = 0
        updated = 0
        unchanged = validation.duplicates_collapsed

        if validation.accepted:
            open_times = [c.open_time for c in validation.accepted]
            existing_rows = {
                _as_utc(row.open_time): row
                for row in session.scalars(
                    select(OHLCVCandleRecord).where(
                        OHLCVCandleRecord.instrument_id == inst.id,
                        OHLCVCandleRecord.interval == interval.value,
                        OHLCVCandleRecord.open_time.in_(open_times),
                    )
                )
            }

            for candle in validation.accepted:
                existing = existing_rows.get(candle.open_time)
                if existing is not None:
                    is_same = (
                        existing.open == candle.open
                        and existing.high == candle.high
                        and existing.low == candle.low
                        and existing.close == candle.close
                        and existing.volume == candle.volume
                    )
                    if is_same:
                        unchanged += 1
                        continue
                    updated += 1
                else:
                    inserted += 1

                values: dict[str, object] = {
                    "id": uuid4(),
                    "instrument_id": inst.id,
                    "interval": candle.interval.value,
                    "open_time": candle.open_time,
                    "close_time": candle.close_time,
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                    "provider": candle.provider.value,
                    "ingested_at": now,
                }
                stmt = _build_upsert_stmt(session, OHLCVCandleRecord, values)
                stmt = stmt.on_conflict_do_update(  # type: ignore[attr-defined]
                    index_elements=["instrument_id", "interval", "open_time"],
                    set_={
                        "close_time": values["close_time"],
                        "open": values["open"],
                        "high": values["high"],
                        "low": values["low"],
                        "close": values["close"],
                        "volume": values["volume"],
                        "provider": values["provider"],
                        "ingested_at": values["ingested_at"],
                    },
                )
                session.execute(stmt)

        session.commit()
        sync_status = (
            SyncStatus.PARTIAL
            if validation.rejected and validation.accepted
            else (
                SyncStatus.FAILED
                if validation.rejected and not validation.accepted
                else SyncStatus.SUCCEEDED
            )
        )
        self._record_sync_finish(
            session,
            run,
            status=sync_status,
            fetched_count=len(raw_candles),
            inserted_count=inserted,
            updated_count=updated,
            duplicate_count=unchanged,
            rejected_count=len(validation.rejected),
            error_message=(
                f"{len(validation.rejected)} candles failed validation."
                if validation.rejected
                else None
            ),
        )
        return {
            "sync_run_id": run.id,
            "symbol": inst.symbol,
            "exchange": inst.exchange,
            "interval": interval.value,
            "provider": self._provider.name.value,
            "fetched_count": len(raw_candles),
            "inserted_count": inserted,
            "updated_count": updated,
            "duplicate_count": unchanged,
            "rejected_count": len(validation.rejected),
            "rejection_reasons": [
                {"symbol": r.symbol, "reason": r.reason, "timestamp": r.timestamp}
                for r in validation.rejected[:20]
            ],
        }

    def get_candles(
        self,
        session: Session,
        *,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        start_utc: datetime | None = None,
        end_utc: datetime | None = None,
        limit: int = 200,
    ) -> dict[str, object]:
        """Read canonical stored OHLCV candles and evaluate series freshness."""
        inst, _ = self.get_instrument_mapping(session, symbol=symbol, exchange=exchange)
        stmt = select(OHLCVCandleRecord).where(
            OHLCVCandleRecord.instrument_id == inst.id,
            OHLCVCandleRecord.interval == interval.value,
        )
        if start_utc is not None:
            stmt = stmt.where(OHLCVCandleRecord.open_time >= _as_utc(start_utc))
        if end_utc is not None:
            stmt = stmt.where(OHLCVCandleRecord.open_time <= _as_utc(end_utc))

        rows = list(session.scalars(stmt.order_by(OHLCVCandleRecord.open_time.asc()).limit(limit)))
        latest_ts = session.scalar(
            select(func.max(OHLCVCandleRecord.open_time)).where(
                OHLCVCandleRecord.instrument_id == inst.id,
                OHLCVCandleRecord.interval == interval.value,
            )
        )
        freshness = evaluate_candle_freshness(
            latest_open_time=latest_ts,
            interval=interval,
            now_utc=_utc_now(),
            calendar=self._calendar,
            daily_max_age_days=self._settings.MARKET_DATA_DAILY_CANDLE_MAX_AGE_DAYS,
            intraday_max_age_seconds=self._settings.MARKET_DATA_INTRADAY_CANDLE_MAX_AGE_SECONDS,
        )
        return {
            "symbol": inst.symbol,
            "exchange": inst.exchange,
            "interval": interval.value,
            "count": len(rows),
            "freshness": freshness,
            "candles": rows,
        }

    def refresh_quotes(
        self,
        session: Session,
        *,
        symbols: list[str],
        exchange: str = "NSE",
    ) -> dict[str, object]:
        """Fetch quotes from provider, validate, compute freshness, and store snapshots."""
        unique_symbols = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
        if not unique_symbols:
            raise AppError(
                code="INVALID_SYMBOLS",
                message="At least one symbol is required.",
                status_code=422,
            )

        inst_by_symbol: dict[str, InstrumentRecord] = {}
        requests: list[SymbolMappingRequest] = []
        missing_symbols: list[str] = []
        for sym in unique_symbols:
            try:
                inst, req = self._require_active_mapping(session, symbol=sym, exchange=exchange)
                inst_by_symbol[inst.symbol] = inst
                requests.append(req)
            except NotFoundError:
                missing_symbols.append(sym)

        if not requests:
            raise NotFoundError(
                f"No mapped instruments found for symbols: {', '.join(missing_symbols)}."
            )

        run = self._record_sync_start(session, sync_type=SyncType.QUOTES)
        try:
            raw_quotes, unfetched = self._provider.fetch_quotes(requests)
        except MarketDataProviderError as exc:
            self._record_sync_finish(
                session,
                run,
                status=SyncStatus.FAILED,
                error_message=exc.message,
            )
            raise

        now = _utc_now()
        validation = validate_quotes(
            raw_quotes,
            now_utc=now,
            calendar=self._calendar,
            max_age_seconds=self._settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS,
        )

        stored: list[MarketQuoteRecord] = []
        for q in validation.accepted:
            matched_inst = inst_by_symbol.get(q.symbol)
            if matched_inst is None:
                continue
            record = MarketQuoteRecord(
                id=uuid4(),
                instrument_id=matched_inst.id,
                provider=q.provider.value,
                ltp=q.ltp,
                open=q.open,
                high=q.high,
                low=q.low,
                close=q.close,
                volume=q.volume,
                net_change=q.net_change,
                percent_change=q.percent_change,
                source_timestamp=q.source_timestamp,
                fetched_at=q.fetched_at,
                is_stale=q.is_stale,
                freshness_reason=q.freshness_reason,
            )
            session.add(record)
            stored.append(record)

        session.commit()
        all_unfetched = sorted(set(unfetched + missing_symbols))
        status = (
            SyncStatus.PARTIAL
            if (validation.rejected or all_unfetched) and stored
            else (SyncStatus.FAILED if not stored else SyncStatus.SUCCEEDED)
        )
        self._record_sync_finish(
            session,
            run,
            status=status,
            fetched_count=len(raw_quotes),
            inserted_count=len(stored),
            rejected_count=len(validation.rejected),
            error_message=(
                f"Unfetched: {', '.join(all_unfetched)}" if all_unfetched else None
            ),
        )
        return {
            "sync_run_id": run.id,
            "provider": self._provider.name.value,
            "stored_count": len(stored),
            "rejected_count": len(validation.rejected),
            "unfetched_symbols": all_unfetched,
            "quotes": stored,
            "instrument_lookup": {inst.id: inst for inst in inst_by_symbol.values()},
        }

    def get_latest_quotes(
        self,
        session: Session,
        *,
        symbols: list[str] | None = None,
        exchange: str = "NSE",
        limit: int = 50,
    ) -> list[tuple[InstrumentRecord, MarketQuoteRecord, bool, str]]:
        """Return the latest stored quote per instrument with recomputed freshness."""
        stmt = select(InstrumentRecord).where(InstrumentRecord.exchange == exchange.upper())
        if symbols:
            normalized = [s.strip().upper() for s in symbols if s.strip()]
            stmt = stmt.where(InstrumentRecord.symbol.in_(normalized))
        instruments = list(session.scalars(stmt.order_by(InstrumentRecord.symbol).limit(limit)))
        now = _utc_now()
        results: list[tuple[InstrumentRecord, MarketQuoteRecord, bool, str]] = []
        for inst in instruments:
            latest = session.scalar(
                select(MarketQuoteRecord)
                .where(MarketQuoteRecord.instrument_id == inst.id)
                .order_by(desc(MarketQuoteRecord.fetched_at))
                .limit(1)
            )
            if latest is None:
                continue
            freshness = evaluate_quote_freshness(
                source_timestamp=latest.source_timestamp,
                fetched_at=latest.fetched_at,
                now_utc=now,
                calendar=self._calendar,
                max_age_seconds=self._settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS,
            )
            results.append((inst, latest, freshness.is_stale, freshness.reason))
        return results

    def get_freshness_report(
        self,
        session: Session,
        *,
        interval: CandleInterval = CandleInterval.ONE_DAY,
        limit: int = 50,
    ) -> list[dict[str, object]]:
        """Evaluate stored candle & quote freshness across tracked instruments."""
        instruments = list(
            session.scalars(
                select(InstrumentRecord)
                .order_by(InstrumentRecord.exchange, InstrumentRecord.symbol)
                .limit(limit)
            )
        )
        now = _utc_now()
        report: list[dict[str, object]] = []
        for inst in instruments:
            latest_candle_ts = session.scalar(
                select(func.max(OHLCVCandleRecord.open_time)).where(
                    OHLCVCandleRecord.instrument_id == inst.id,
                    OHLCVCandleRecord.interval == interval.value,
                )
            )
            candle_eval = evaluate_candle_freshness(
                latest_open_time=latest_candle_ts,
                interval=interval,
                now_utc=now,
                calendar=self._calendar,
                daily_max_age_days=self._settings.MARKET_DATA_DAILY_CANDLE_MAX_AGE_DAYS,
                intraday_max_age_seconds=self._settings.MARKET_DATA_INTRADAY_CANDLE_MAX_AGE_SECONDS,
            )
            latest_quote = session.scalar(
                select(MarketQuoteRecord)
                .where(MarketQuoteRecord.instrument_id == inst.id)
                .order_by(desc(MarketQuoteRecord.fetched_at))
                .limit(1)
            )
            quote_eval = (
                evaluate_quote_freshness(
                    source_timestamp=latest_quote.source_timestamp,
                    fetched_at=latest_quote.fetched_at,
                    now_utc=now,
                    calendar=self._calendar,
                    max_age_seconds=self._settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS,
                )
                if latest_quote is not None
                else None
            )
            report.append(
                {
                    "instrument_id": inst.id,
                    "symbol": inst.symbol,
                    "exchange": inst.exchange,
                    "interval": interval.value,
                    "latest_candle_time": _as_utc(latest_candle_ts) if latest_candle_ts else None,
                    "candle_is_stale": candle_eval.is_stale,
                    "candle_freshness_reason": candle_eval.reason,
                    "latest_quote_time": (
                        _as_utc(latest_quote.source_timestamp)
                        if latest_quote and latest_quote.source_timestamp
                        else (_as_utc(latest_quote.fetched_at) if latest_quote else None)
                    ),
                    "quote_is_stale": quote_eval.is_stale if quote_eval else True,
                    "quote_freshness_reason": (
                        quote_eval.reason if quote_eval else "No quote stored."
                    ),
                }
            )
        return report

    def list_sync_runs(self, session: Session, *, limit: int = 50) -> list[MarketDataSyncRunRecord]:
        """Return recent market-data ingestion audit runs."""
        return list(
            session.scalars(
                select(MarketDataSyncRunRecord)
                .order_by(desc(MarketDataSyncRunRecord.started_at))
                .limit(limit)
            )
        )

    def count_instruments(self, session: Session) -> int:
        return int(session.scalar(select(func.count()).select_from(InstrumentRecord)) or 0)

    def get_instrument_by_id(
        self,
        session: Session,
        instrument_id: UUID,
    ) -> InstrumentRecord | None:
        return session.get(InstrumentRecord, instrument_id)
