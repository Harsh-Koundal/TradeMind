"""SQLAlchemy 2.0 ORM models for TradeMind AI Phase 0 foundation schema.

Notes:
- All monetary columns use fixed-precision `Numeric(18, 4)` (never `Float`).
- All share/unit quantities use fixed-precision `Numeric(18, 6)` (never `Float`).
- Database CHECK constraints enforce `execution_mode = 'PAPER'` as defense-in-depth.
- No trading strategy, AI/LLM, or broker execution tables belong in Phase 0.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from trademind.db.base import Base, TimestampMixin, utc_now
from trademind.domain.enums import (
    AssetClass,
    Currency,
    ExecutionMode,
    OrderSide,
    OrderStatus,
    OrderType,
)


class InstrumentRecord(Base):
    """Reference instrument metadata (equities/ETFs)."""

    __tablename__ = "instruments"
    __table_args__ = (
        UniqueConstraint("exchange", "symbol", name="exchange_symbol"),
        CheckConstraint("asset_class IN ('EQUITY', 'ETF')", name="valid_asset_class"),
        CheckConstraint("currency IN ('USD', 'INR', 'EUR', 'GBP')", name="valid_currency"),
        Index("ix_instruments_symbol", "symbol"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    asset_class: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=AssetClass.EQUITY.value,
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default=Currency.USD.value,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )


class PaperAccountRecord(TimestampMixin, Base):
    """Single-user simulated paper account (PAPER mode strictly enforced)."""

    __tablename__ = "paper_accounts"
    __table_args__ = (
        CheckConstraint("execution_mode = 'PAPER'", name="paper_mode_only"),
        CheckConstraint("initial_cash_balance >= 0", name="initial_cash_non_negative"),
        CheckConstraint("cash_balance >= 0", name="cash_balance_non_negative"),
        CheckConstraint(
            "base_currency IN ('USD', 'INR', 'EUR', 'GBP')",
            name="valid_base_currency",
        ),
    )

    kill_switch: Mapped[bool] = mapped_column(Boolean, server_default=false())
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    execution_mode: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ExecutionMode.PAPER.value,
    )
    base_currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default=Currency.USD.value,
    )
    initial_cash_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=False,
    )
    cash_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=False,
    )

    reserved_cash: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        CheckConstraint(
            "reserved_cash >= 0 AND reserved_cash <= cash_balance", name="cash_reserved"
        ),
        server_default="0",
    )
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 4), server_default="0")

    positions: Mapped[list["PaperPositionRecord"]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
    )
    orders: Mapped[list["PaperOrderRecord"]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
    )


class PaperPositionRecord(Base):
    """Simulated holding for a single instrument within a paper account."""

    __tablename__ = "paper_positions"
    __table_args__ = (
        UniqueConstraint("account_id", "instrument_id", name="account_instrument"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
        CheckConstraint("average_cost >= 0", name="average_cost_non_negative"),
        CheckConstraint("currency IN ('USD', 'INR', 'EUR', 'GBP')", name="valid_currency"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("paper_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    instrument_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 6, asdecimal=True),
        nullable=False,
    )
    reserved_shares: Mapped[Decimal] = mapped_column(
        Numeric(18, 6),
        CheckConstraint(
            "reserved_shares >= 0 AND reserved_shares <= quantity", name="shares_reserved"
        ),
        server_default="0",
    )
    cost_basis: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), CheckConstraint("cost_basis >= 0", name="basis"), server_default="0"
    )
    average_cost: Mapped[Decimal] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    account: Mapped[PaperAccountRecord] = relationship(back_populates="positions")
    instrument: Mapped[InstrumentRecord] = relationship()


class PaperOrderRecord(TimestampMixin, Base):
    """Simulated order record (no live broker execution exists)."""

    __tablename__ = "paper_orders"
    __table_args__ = (
        CheckConstraint("execution_mode = 'PAPER'", name="paper_mode_only"),
        CheckConstraint("side IN ('BUY', 'SELL')", name="valid_side"),
        CheckConstraint("order_type IN ('MARKET', 'LIMIT')", name="valid_order_type"),
        CheckConstraint(
            "status IN ('PENDING', 'PARTIALLY_FILLED', 'FILLED', 'CANCELLED', 'REJECTED')",
            name="valid_status",
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "(order_type = 'LIMIT' AND limit_price IS NOT NULL AND limit_price > 0) "
            "OR (order_type = 'MARKET' AND limit_price IS NULL)",
            name="limit_price_matches_order_type",
        ),
        CheckConstraint("currency IN ('USD', 'INR', 'EUR', 'GBP')", name="valid_currency"),
        Index("ix_paper_orders_active", "account_id", "status", "expires_at"),
        Index("ix_paper_orders_account_created", "account_id", "created_at"),
    )

    provider: Mapped[str | None] = mapped_column(String(32))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_cursor: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(String(64))
    filled_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 6),
        CheckConstraint(
            "filled_quantity >= 0 AND filled_quantity <= quantity", name="filled_quantity_bounds"
        ),
        server_default="0",
    )
    reserved_cash: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        CheckConstraint(
            "reserved_cash >= 0 AND (side = 'BUY' OR reserved_cash = 0)",
            name="reserved_cash_bounds",
        ),
        server_default="0",
    )
    reserved_shares: Mapped[Decimal] = mapped_column(
        Numeric(18, 6),
        CheckConstraint(
            "reserved_shares >= 0 AND reserved_shares <= quantity - filled_quantity "
            "AND (side = 'SELL' OR reserved_shares = 0)",
            name="reserved_shares_bounds",
        ),
        server_default="0",
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("paper_accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    instrument_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_order_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    execution_mode: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ExecutionMode.PAPER.value,
    )
    side: Mapped[str] = mapped_column(String(8), nullable=False, default=OrderSide.BUY.value)
    order_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=OrderType.MARKET.value,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=OrderStatus.PENDING.value,
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 6, asdecimal=True),
        nullable=False,
    )
    limit_price: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=True,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)

    account: Mapped[PaperAccountRecord] = relationship(back_populates="orders")
    instrument: Mapped[InstrumentRecord] = relationship()
    fills: Mapped[list["PaperFillRecord"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )


class PaperFillRecord(Base):
    """Simulated fill execution record linked to a paper order."""

    __tablename__ = "paper_fills"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("price > 0", name="price_positive"),
        Index("uq_paper_fill_quote", "order_id", "quote_id", unique=True),
        CheckConstraint("commission >= 0", name="commission_non_negative"),
        CheckConstraint("currency IN ('USD', 'INR', 'EUR', 'GBP')", name="valid_currency"),
    )

    quote_id: Mapped[UUID | None] = mapped_column(Uuid)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("paper_orders.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 6, asdecimal=True),
        nullable=False,
    )
    price: Mapped[Decimal] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=False,
    )
    commission: Mapped[Decimal] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=False,
        default=Decimal("0.0000"),
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    filled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    order: Mapped[PaperOrderRecord] = relationship(back_populates="fills")


class InstrumentProviderMappingRecord(Base):
    """Maps a canonical instrument to a market-data provider's token & trading symbol."""

    __tablename__ = "instrument_provider_mappings"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "exchange_segment",
            "provider_token",
            name="provider_segment_token",
        ),
        UniqueConstraint("provider", "instrument_id", name="provider_instrument"),
        CheckConstraint("lot_size >= 1", name="lot_size_positive"),
        CheckConstraint("tick_size > 0", name="tick_size_positive"),
        CheckConstraint(
            "provider IN ('fixture', 'angel_one')",
            name="valid_provider",
        ),
        Index("ix_ipm_provider_trading_symbol", "provider", "trading_symbol"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    instrument_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange_segment: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_token: Mapped[str] = mapped_column(String(64), nullable=False)
    trading_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    lot_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tick_size: Mapped[Decimal] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=False,
        default=Decimal("0.0500"),
    )
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    instrument: Mapped[InstrumentRecord] = relationship()


class OHLCVCandleRecord(Base):
    """Canonical historical OHLCV bar deduplicated on (instrument_id, interval, open_time)."""

    __tablename__ = "ohlcv_candles"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "interval",
            "open_time",
            name="instrument_interval_open_time",
        ),
        CheckConstraint(
            "interval IN ('ONE_MINUTE', 'THREE_MINUTE', 'FIVE_MINUTE', 'TEN_MINUTE', "
            "'FIFTEEN_MINUTE', 'THIRTY_MINUTE', 'ONE_HOUR', 'ONE_DAY')",
            name="valid_interval",
        ),
        CheckConstraint("open > 0", name="open_positive"),
        CheckConstraint("high > 0", name="high_positive"),
        CheckConstraint("low > 0", name="low_positive"),
        CheckConstraint("close > 0", name="close_positive"),
        CheckConstraint("high >= low", name="high_gte_low"),
        CheckConstraint("volume >= 0", name="volume_non_negative"),
        CheckConstraint("provider IN ('fixture', 'angel_one')", name="valid_provider"),
        Index("ix_ohlcv_candles_lookup", "instrument_id", "interval", "open_time"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    instrument_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    interval: Mapped[str] = mapped_column(String(24), nullable=False)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    instrument: Mapped[InstrumentRecord] = relationship()


class MarketQuoteRecord(Base):
    """Canonical stored market quote snapshot with freshness evaluation."""

    __tablename__ = "market_quotes"
    __table_args__ = (
        CheckConstraint("ltp > 0", name="ltp_positive"),
        CheckConstraint("volume IS NULL OR volume >= 0", name="volume_non_negative"),
        CheckConstraint("provider IN ('fixture', 'angel_one')", name="valid_provider"),
        Index("ix_market_quotes_instrument_fetched", "instrument_id", "fetched_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    instrument_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    ltp: Mapped[Decimal] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=False)
    open: Mapped[Decimal | None] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=True)
    high: Mapped[Decimal | None] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=True)
    low: Mapped[Decimal | None] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=True)
    close: Mapped[Decimal | None] = mapped_column(Numeric(18, 4, asdecimal=True), nullable=True)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    net_change: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=True,
    )
    percent_change: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=True,
    )
    source_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    freshness_reason: Mapped[str] = mapped_column(String(255), nullable=False)

    instrument: Mapped[InstrumentRecord] = relationship()


class MarketDataSyncRunRecord(Base):
    """Audit record for each market-data ingestion job execution."""

    __tablename__ = "market_data_sync_runs"
    __table_args__ = (
        CheckConstraint(
            "sync_type IN ('INSTRUMENTS', 'CANDLES', 'QUOTES')",
            name="valid_sync_type",
        ),
        CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED')",
            name="valid_status",
        ),
        CheckConstraint("provider IN ('fixture', 'angel_one')", name="valid_provider"),
        Index("ix_market_data_sync_runs_started", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    sync_type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    interval: Mapped[str | None] = mapped_column(String(24), nullable=True)
    fetched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    inserted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SignalCandidateRecord(Base):
    """Persisted Phase 2 research signal candidate (BUY/SELL/HOLD — never an order)."""

    __tablename__ = "signal_candidates"
    __table_args__ = (
        CheckConstraint("action IN ('BUY', 'SELL', 'HOLD')", name="valid_action"),
        CheckConstraint(
            "status IN ('ACTIVE', 'EXPIRED', 'INSUFFICIENT_DATA')",
            name="valid_status",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="confidence_bounds",
        ),
        CheckConstraint("is_experimental = true", name="experimental_only"),
        CheckConstraint(
            "interval IN ('ONE_MINUTE', 'THREE_MINUTE', 'FIVE_MINUTE', 'TEN_MINUTE', "
            "'FIFTEEN_MINUTE', 'THIRTY_MINUTE', 'ONE_HOUR', 'ONE_DAY')",
            name="valid_interval",
        ),
        Index("ix_signal_candidates_symbol_time", "instrument_id", "as_of_time"),
        Index("ix_signal_candidates_strategy", "strategy_id", "strategy_version"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    instrument_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("instruments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    interval: Mapped[str] = mapped_column(String(24), nullable=False)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(24), nullable=False)
    config_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    is_experimental: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4, asdecimal=True), nullable=False)
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    factors: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    missing_data: Mapped[list[dict[str, object]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    indicators: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    reference_close: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=True,
    )
    atr_at_signal: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4, asdecimal=True),
        nullable=True,
    )
    as_of_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    candle_open_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    candle_close_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    instrument: Mapped[InstrumentRecord] = relationship()


class PortfolioEntry(Base):
    """Signed changes in virtual balances, sequenced within the account lock."""

    __tablename__ = "portfolio_ledger"
    __table_args__ = (
        UniqueConstraint("account_id", "request_id", name="portfolio_request"),
        CheckConstraint(
            "kind IN ('OPEN','BUY','SELL','RESERVE_CASH','RELEASE_CASH',"
            "'RESERVE_SHARES','RELEASE_SHARES')",
            name="kind",
        ),
        Index("ix_ledger_account_sequence", "account_id", "sequence"),
    )
    order_id: Mapped[UUID | None] = mapped_column(Uuid)
    tax: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), CheckConstraint("tax >= 0", name="tax_bounds"), server_default="0"
    )
    fee: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), CheckConstraint("fee >= 0", name="fee_bounds"), server_default="0"
    )
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("paper_accounts.id"))
    request_id: Mapped[UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(20))
    instrument_id: Mapped[UUID | None] = mapped_column(ForeignKey("instruments.id"))
    price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    cash_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    reserved_cash_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    shares_delta: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    reserved_shares_delta: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    basis_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    realized_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class BacktestRun(Base):
    """Frozen replay inputs and results. Each portfolio has a separate PAPER account."""

    __tablename__ = "backtest_runs"
    __table_args__ = (Index("ix_backtest_created", "created_at", "id"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    symbol: Mapped[str] = mapped_column(String(32))
    fingerprint: Mapped[str] = mapped_column(String(64))
    inputs: Mapped[dict[str, object]] = mapped_column(JSON)
    results: Mapped[dict[str, object]] = mapped_column(JSON)


class AIUsageRecord(Base):
    """Atomic cumulative upper-bound API spend in micro-USD per UTC day."""

    __tablename__ = "ai_usage"
    __table_args__ = (CheckConstraint("reserved_micros >= 0", name="usage_nonnegative"),)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    reserved_micros: Mapped[int] = mapped_column(BigInteger)


class AutomationStateRecord(Base):
    """Singleton control state for automated PAPER engine (pause, resume, kill switch)."""

    __tablename__ = "automation_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton_row"),
        CheckConstraint("state IN ('RUNNING', 'PAUSED', 'KILLED')", name="valid_state"),
        CheckConstraint("execution_mode = 'PAPER'", name="paper_mode_only"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="RUNNING")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="PAPER")
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    killed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_market_data_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_cycle_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_monitor_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_daily_report_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class AutomationJobRecord(Base):
    """Idempotent audit log for scheduled and manual automation jobs."""

    __tablename__ = "automation_jobs"
    __table_args__ = (
        CheckConstraint("execution_mode = 'PAPER'", name="paper_mode_only"),
        CheckConstraint(
            "job_type IN ('MARKET_DATA_SYNC', 'PRE_OPEN_SYNC', 'STRATEGY_CYCLE', "
            "'ORDER_MONITOR', 'DAILY_REPORT', 'RESTART_RECOVERY', 'HEARTBEAT')",
            name="valid_job_type",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'SKIPPED', 'FAILED')",
            name="valid_status",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_automation_jobs_type_status", "job_type", "status"),
        Index("ix_automation_jobs_started", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="PAPER")
    worker_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)


class WorkerHeartbeatRecord(Base):
    """Durable heartbeat registry for Celery worker, beat scheduler, and API processes."""

    __tablename__ = "worker_heartbeats"
    __table_args__ = (
        CheckConstraint("role IN ('worker', 'beat', 'api')", name="valid_role"),
        CheckConstraint("status IN ('ONLINE', 'DEGRADED', 'OFFLINE')", name="valid_status"),
        CheckConstraint("execution_mode = 'PAPER'", name="paper_mode_only"),
    )

    worker_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    hostname: Mapped[str] = mapped_column(String(128), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ONLINE")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="PAPER")
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)


class DailyReportRecord(Base):
    """Idempotent end-of-day operational & paper-portfolio summary per IST date."""

    __tablename__ = "daily_reports"
    __table_args__ = (CheckConstraint("execution_mode = 'PAPER'", name="paper_mode_only"),)

    report_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    timezone: Mapped[str] = mapped_column(String(32), nullable=False, default="Asia/Kolkata")
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="PAPER")
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    summary: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)


class MonitoringAlertRecord(Base):
    """Deduplicated alerts raised by independent order, position, and worker monitoring."""

    __tablename__ = "monitoring_alerts"
    __table_args__ = (
        CheckConstraint("severity IN ('INFO', 'WARNING', 'CRITICAL')", name="valid_severity"),
        CheckConstraint(
            "category IN ('PENDING_ORDER', 'OPEN_POSITION', 'STALE_QUOTE', "
            "'WORKER_HEALTH', 'LOSS_LIMIT', 'RECOVERY', 'KILL_SWITCH')",
            name="valid_category",
        ),
        Index("ix_monitoring_alerts_created", "created_at"),
        Index("ix_monitoring_alerts_ack", "acknowledged"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    alert_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    details: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class ForwardRun(Base):
    __tablename__ = "forward_runs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    instrument_id: Mapped[UUID] = mapped_column(ForeignKey("instruments.id"))
    plan: Mapped[str] = mapped_column(String)


class ForwardSession(Base):
    __tablename__ = "forward_sessions"

    run_id: Mapped[UUID] = mapped_column(ForeignKey("forward_runs.id"), primary_key=True)
    session_day: Mapped[str] = mapped_column(String(10), primary_key=True)
    journal: Mapped[str] = mapped_column(String)


class HandoffGuard(Base):
    """One local review slot. Never contains account snapshots or MCP responses."""

    __tablename__ = "handoff_guard"
    __table_args__ = (CheckConstraint("slot = 1", name="single_slot"),)

    slot: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    intent: Mapped[UUID | None] = mapped_column(Uuid)
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    account_digest: Mapped[str | None] = mapped_column(String(64))
    expires: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unresolved: Mapped[bool] = mapped_column(Boolean, server_default=false())
