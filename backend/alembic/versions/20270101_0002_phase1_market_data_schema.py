"""Phase 1 canonical market-data schema migration.

Revision ID: 20270101_0002
Revises: 20270101_0001
Create Date: 2027-01-01 00:01:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20270101_0002"
down_revision: str | None = "20270101_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "instrument_provider_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("exchange_segment", sa.String(length=16), nullable=False),
        sa.Column("provider_token", sa.String(length=64), nullable=False),
        sa.Column("trading_symbol", sa.String(length=64), nullable=False),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("tick_size", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "lot_size >= 1",
            name=op.f("ck_instrument_provider_mappings_lot_size_positive"),
        ),
        sa.CheckConstraint(
            "tick_size > 0",
            name=op.f("ck_instrument_provider_mappings_tick_size_positive"),
        ),
        sa.CheckConstraint(
            "provider IN ('fixture', 'angel_one')",
            name=op.f("ck_instrument_provider_mappings_valid_provider"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_instrument_provider_mappings_instrument_id_instruments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instrument_provider_mappings")),
        sa.UniqueConstraint(
            "provider",
            "exchange_segment",
            "provider_token",
            name="provider_segment_token",
        ),
        sa.UniqueConstraint("provider", "instrument_id", name="provider_instrument"),
    )
    op.create_index(
        op.f("ix_instrument_provider_mappings_instrument_id"),
        "instrument_provider_mappings",
        ["instrument_id"],
        unique=False,
    )
    op.create_index(
        "ix_ipm_provider_trading_symbol",
        "instrument_provider_mappings",
        ["provider", "trading_symbol"],
        unique=False,
    )

    op.create_table(
        "ohlcv_candles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("interval", sa.String(length=24), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("high", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("low", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("close", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "interval IN ('ONE_MINUTE', 'THREE_MINUTE', 'FIVE_MINUTE', 'TEN_MINUTE', "
            "'FIFTEEN_MINUTE', 'THIRTY_MINUTE', 'ONE_HOUR', 'ONE_DAY')",
            name=op.f("ck_ohlcv_candles_valid_interval"),
        ),
        sa.CheckConstraint("open > 0", name=op.f("ck_ohlcv_candles_open_positive")),
        sa.CheckConstraint("high > 0", name=op.f("ck_ohlcv_candles_high_positive")),
        sa.CheckConstraint("low > 0", name=op.f("ck_ohlcv_candles_low_positive")),
        sa.CheckConstraint("close > 0", name=op.f("ck_ohlcv_candles_close_positive")),
        sa.CheckConstraint("high >= low", name=op.f("ck_ohlcv_candles_high_gte_low")),
        sa.CheckConstraint("volume >= 0", name=op.f("ck_ohlcv_candles_volume_non_negative")),
        sa.CheckConstraint(
            "provider IN ('fixture', 'angel_one')",
            name=op.f("ck_ohlcv_candles_valid_provider"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_ohlcv_candles_instrument_id_instruments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ohlcv_candles")),
        sa.UniqueConstraint(
            "instrument_id",
            "interval",
            "open_time",
            name="instrument_interval_open_time",
        ),
    )
    op.create_index(
        "ix_ohlcv_candles_lookup",
        "ohlcv_candles",
        ["instrument_id", "interval", "open_time"],
        unique=False,
    )

    op.create_table(
        "market_quotes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("ltp", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("open", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("high", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("low", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("close", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("net_change", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("percent_change", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_stale", sa.Boolean(), nullable=False),
        sa.Column("freshness_reason", sa.String(length=255), nullable=False),
        sa.CheckConstraint("ltp > 0", name=op.f("ck_market_quotes_ltp_positive")),
        sa.CheckConstraint(
            "volume IS NULL OR volume >= 0",
            name=op.f("ck_market_quotes_volume_non_negative"),
        ),
        sa.CheckConstraint(
            "provider IN ('fixture', 'angel_one')",
            name=op.f("ck_market_quotes_valid_provider"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_market_quotes_instrument_id_instruments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_quotes")),
    )
    op.create_index(
        "ix_market_quotes_instrument_fetched",
        "market_quotes",
        ["instrument_id", "fetched_at"],
        unique=False,
    )

    op.create_table(
        "market_data_sync_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("sync_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=True),
        sa.Column("interval", sa.String(length=24), nullable=True),
        sa.Column("fetched_count", sa.Integer(), nullable=False),
        sa.Column("inserted_count", sa.Integer(), nullable=False),
        sa.Column("updated_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "sync_type IN ('INSTRUMENTS', 'CANDLES', 'QUOTES')",
            name=op.f("ck_market_data_sync_runs_valid_sync_type"),
        ),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED')",
            name=op.f("ck_market_data_sync_runs_valid_status"),
        ),
        sa.CheckConstraint(
            "provider IN ('fixture', 'angel_one')",
            name=op.f("ck_market_data_sync_runs_valid_provider"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_data_sync_runs")),
    )
    op.create_index(
        "ix_market_data_sync_runs_started",
        "market_data_sync_runs",
        ["started_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_market_data_sync_runs_started", table_name="market_data_sync_runs")
    op.drop_table("market_data_sync_runs")

    op.drop_index("ix_market_quotes_instrument_fetched", table_name="market_quotes")
    op.drop_table("market_quotes")

    op.drop_index("ix_ohlcv_candles_lookup", table_name="ohlcv_candles")
    op.drop_table("ohlcv_candles")

    op.drop_index("ix_ipm_provider_trading_symbol", table_name="instrument_provider_mappings")
    op.drop_index(
        op.f("ix_instrument_provider_mappings_instrument_id"),
        table_name="instrument_provider_mappings",
    )
    op.drop_table("instrument_provider_mappings")
