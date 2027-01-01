"""Phase 2 research signal candidates schema migration.

Revision ID: 20270101_0003
Revises: 20270101_0002
Create Date: 2027-01-01 00:02:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20270101_0003"
down_revision: str | None = "20270101_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "signal_candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("interval", sa.String(length=24), nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("strategy_version", sa.String(length=24), nullable=False),
        sa.Column("config_hash", sa.String(length=32), nullable=False),
        sa.Column("is_experimental", sa.Boolean(), nullable=False),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("summary", sa.String(length=1000), nullable=False),
        sa.Column("factors", sa.JSON(), nullable=False),
        sa.Column("missing_data", sa.JSON(), nullable=False),
        sa.Column("indicators", sa.JSON(), nullable=False),
        sa.Column("reference_close", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("atr_at_signal", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("as_of_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("candle_open_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("candle_close_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('BUY', 'SELL', 'HOLD')",
            name=op.f("ck_signal_candidates_valid_action"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'EXPIRED', 'INSUFFICIENT_DATA')",
            name=op.f("ck_signal_candidates_valid_status"),
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name=op.f("ck_signal_candidates_confidence_bounds"),
        ),
        sa.CheckConstraint(
            "is_experimental = true",
            name=op.f("ck_signal_candidates_experimental_only"),
        ),
        sa.CheckConstraint(
            "interval IN ('ONE_MINUTE', 'THREE_MINUTE', 'FIVE_MINUTE', 'TEN_MINUTE', "
            "'FIFTEEN_MINUTE', 'THIRTY_MINUTE', 'ONE_HOUR', 'ONE_DAY')",
            name=op.f("ck_signal_candidates_valid_interval"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_signal_candidates_instrument_id_instruments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_signal_candidates")),
    )
    op.create_index(
        "ix_signal_candidates_symbol_time",
        "signal_candidates",
        ["instrument_id", "as_of_time"],
        unique=False,
    )
    op.create_index(
        "ix_signal_candidates_strategy",
        "signal_candidates",
        ["strategy_id", "strategy_version"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_signal_candidates_strategy", table_name="signal_candidates")
    op.drop_index("ix_signal_candidates_symbol_time", table_name="signal_candidates")
    op.drop_table("signal_candidates")
