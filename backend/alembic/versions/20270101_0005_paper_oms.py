"""Durable paper order progress, kill switch and ledger attribution."""

import sqlalchemy as sa
from alembic import op

revision = "20270101_0005"
down_revision = "20270101_0004"


def upgrade() -> None:
    op.add_column(
        "paper_accounts",
        sa.Column("kill_switch", sa.Boolean, server_default=sa.false(), nullable=False),
    )
    op.add_column("paper_orders", sa.Column("provider", sa.String(32), nullable=True))
    op.add_column(
        "paper_orders", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "paper_orders", sa.Column("event_cursor", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("paper_orders", sa.Column("closed_reason", sa.String(64), nullable=True))
    op.add_column(
        "paper_orders",
        sa.Column(
            "filled_quantity",
            sa.Numeric(18, 6),
            sa.CheckConstraint(
                "filled_quantity >= 0 AND filled_quantity <= quantity",
                name="filled_quantity_bounds",
            ),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "paper_orders",
        sa.Column(
            "reserved_cash",
            sa.Numeric(18, 4),
            sa.CheckConstraint(
                "reserved_cash >= 0 AND (side = 'BUY' OR reserved_cash = 0)",
                name="reserved_cash_bounds",
            ),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "paper_orders",
        sa.Column(
            "reserved_shares",
            sa.Numeric(18, 6),
            sa.CheckConstraint(
                "reserved_shares >= 0 AND reserved_shares <= quantity - filled_quantity "
                "AND (side = 'SELL' OR reserved_shares = 0)",
                name="reserved_shares_bounds",
            ),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column("paper_fills", sa.Column("quote_id", sa.Uuid, nullable=True))
    op.add_column("portfolio_ledger", sa.Column("order_id", sa.Uuid, nullable=True))
    op.add_column(
        "portfolio_ledger",
        sa.Column(
            "fee",
            sa.Numeric(18, 4),
            sa.CheckConstraint("fee >= 0", name="fee_bounds"),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_index("uq_paper_fill_quote", "paper_fills", ["order_id", "quote_id"], unique=True)
    op.create_index(
        "ix_paper_orders_active", "paper_orders", ["account_id", "status", "expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_paper_orders_active", table_name="paper_orders")
    op.drop_index("uq_paper_fill_quote", table_name="paper_fills")
    op.drop_column("portfolio_ledger", "fee")
    op.drop_column("portfolio_ledger", "order_id")
    op.drop_column("paper_fills", "quote_id")
    op.drop_column("paper_orders", "reserved_shares")
    op.drop_column("paper_orders", "reserved_cash")
    op.drop_column("paper_orders", "filled_quantity")
    op.drop_column("paper_orders", "closed_reason")
    op.drop_column("paper_orders", "event_cursor")
    op.drop_column("paper_orders", "expires_at")
    op.drop_column("paper_orders", "provider")
    op.drop_column("paper_accounts", "kill_switch")
