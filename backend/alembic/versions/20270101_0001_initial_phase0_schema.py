"""Initial Phase 0 schema with PAPER-only and Decimal precision constraints.

Revision ID: 20270101_0001
Revises: None
Create Date: 2027-01-01 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20270101_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "instruments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("asset_class", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "asset_class IN ('EQUITY', 'ETF')",
            name=op.f("ck_instruments_valid_asset_class"),
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'INR', 'EUR', 'GBP')",
            name=op.f("ck_instruments_valid_currency"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instruments")),
        sa.UniqueConstraint("exchange", "symbol", name="exchange_symbol"),
    )
    op.create_index("ix_instruments_symbol", "instruments", ["symbol"], unique=False)

    op.create_table(
        "paper_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("base_currency", sa.String(length=3), nullable=False),
        sa.Column("initial_cash_balance", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("cash_balance", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "execution_mode = 'PAPER'",
            name=op.f("ck_paper_accounts_paper_mode_only"),
        ),
        sa.CheckConstraint(
            "initial_cash_balance >= 0",
            name=op.f("ck_paper_accounts_initial_cash_non_negative"),
        ),
        sa.CheckConstraint(
            "cash_balance >= 0",
            name=op.f("ck_paper_accounts_cash_balance_non_negative"),
        ),
        sa.CheckConstraint(
            "base_currency IN ('USD', 'INR', 'EUR', 'GBP')",
            name=op.f("ck_paper_accounts_valid_base_currency"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_accounts")),
        sa.UniqueConstraint("name", name=op.f("uq_paper_accounts_name")),
    )

    op.create_table(
        "paper_positions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("average_cost", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 0", name=op.f("ck_paper_positions_quantity_non_negative")),
        sa.CheckConstraint(
            "average_cost >= 0",
            name=op.f("ck_paper_positions_average_cost_non_negative"),
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'INR', 'EUR', 'GBP')",
            name=op.f("ck_paper_positions_valid_currency"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["paper_accounts.id"],
            name=op.f("fk_paper_positions_account_id_paper_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_paper_positions_instrument_id_instruments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_positions")),
        sa.UniqueConstraint("account_id", "instrument_id", name="account_instrument"),
    )
    op.create_index(
        op.f("ix_paper_positions_account_id"),
        "paper_positions",
        ["account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_paper_positions_instrument_id"), "paper_positions", ["instrument_id"], unique=False
    )

    op.create_table(
        "paper_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("client_order_id", sa.String(length=64), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("order_type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("limit_price", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "execution_mode = 'PAPER'",
            name=op.f("ck_paper_orders_paper_mode_only"),
        ),
        sa.CheckConstraint("side IN ('BUY', 'SELL')", name=op.f("ck_paper_orders_valid_side")),
        sa.CheckConstraint(
            "order_type IN ('MARKET', 'LIMIT')",
            name=op.f("ck_paper_orders_valid_order_type"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PARTIALLY_FILLED', 'FILLED', 'CANCELLED', 'REJECTED')",
            name=op.f("ck_paper_orders_valid_status"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_paper_orders_quantity_positive")),
        sa.CheckConstraint(
            "(order_type = 'LIMIT' AND limit_price IS NOT NULL AND limit_price > 0) "
            "OR (order_type = 'MARKET' AND limit_price IS NULL)",
            name=op.f("ck_paper_orders_limit_price_matches_order_type"),
        ),
        sa.CheckConstraint(
            "currency IN ('USD', 'INR', 'EUR', 'GBP')",
            name=op.f("ck_paper_orders_valid_currency"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["paper_accounts.id"],
            name=op.f("fk_paper_orders_account_id_paper_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
            name=op.f("fk_paper_orders_instrument_id_instruments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_orders")),
        sa.UniqueConstraint("client_order_id", name=op.f("uq_paper_orders_client_order_id")),
    )
    op.create_index(
        "ix_paper_orders_account_created",
        "paper_orders",
        ["account_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_paper_orders_instrument_id"),
        "paper_orders",
        ["instrument_id"],
        unique=False,
    )

    op.create_table(
        "paper_fills",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("price", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("commission", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_paper_fills_quantity_positive")),
        sa.CheckConstraint("price > 0", name=op.f("ck_paper_fills_price_positive")),
        sa.CheckConstraint("commission >= 0", name=op.f("ck_paper_fills_commission_non_negative")),
        sa.CheckConstraint(
            "currency IN ('USD', 'INR', 'EUR', 'GBP')",
            name=op.f("ck_paper_fills_valid_currency"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["paper_orders.id"],
            name=op.f("fk_paper_fills_order_id_paper_orders"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_fills")),
    )
    op.create_index(op.f("ix_paper_fills_order_id"), "paper_fills", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_paper_fills_order_id"), table_name="paper_fills")
    op.drop_table("paper_fills")

    op.drop_index(op.f("ix_paper_orders_instrument_id"), table_name="paper_orders")
    op.drop_index("ix_paper_orders_account_created", table_name="paper_orders")
    op.drop_table("paper_orders")

    op.drop_index(op.f("ix_paper_positions_instrument_id"), table_name="paper_positions")
    op.drop_index(op.f("ix_paper_positions_account_id"), table_name="paper_positions")
    op.drop_table("paper_positions")

    op.drop_table("paper_accounts")

    op.drop_index("ix_instruments_symbol", table_name="instruments")
    op.drop_table("instruments")
