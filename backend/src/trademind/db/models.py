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
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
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
        Index("ix_paper_orders_account_created", "account_id", "created_at"),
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
        CheckConstraint("commission >= 0", name="commission_non_negative"),
        CheckConstraint("currency IN ('USD', 'INR', 'EUR', 'GBP')", name="valid_currency"),
    )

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
