"""Save historical simulations independently of the operational account."""

import sqlalchemy as sa
from alembic import op

revision = "20270101_0006"
down_revision = "20270101_0005"


def upgrade() -> None:
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("inputs", sa.JSON, nullable=False),
        sa.Column("results", sa.JSON, nullable=False),
    )
    op.create_index("ix_backtest_created", "backtest_runs", ["created_at", "id"])
    op.add_column(
        "portfolio_ledger",
        sa.Column(
            "tax",
            sa.Numeric(18, 4),
            sa.CheckConstraint("tax >= 0", name="tax_bounds"),
            server_default="0",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("portfolio_ledger", "tax")
    op.drop_table("backtest_runs")
