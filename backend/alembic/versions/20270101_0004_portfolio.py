"""Virtual INR portfolio and append-only journal."""

import sqlalchemy as sa
from alembic import op

revision = "20270101_0004"
down_revision = "20270101_0003"


def upgrade() -> None:
    money = sa.Numeric(18, 4)
    shares = sa.Numeric(18, 6)
    op.add_column(
        "paper_accounts",
        sa.Column(
            "reserved_cash",
            money,
            sa.CheckConstraint(
                "reserved_cash >= 0 AND reserved_cash <= cash_balance", name="cash_reserved"
            ),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "paper_accounts", sa.Column("realized_pnl", money, nullable=False, server_default="0")
    )
    op.add_column(
        "paper_positions",
        sa.Column(
            "reserved_shares",
            shares,
            sa.CheckConstraint(
                "reserved_shares >= 0 AND reserved_shares <= quantity", name="shares_reserved"
            ),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "paper_positions",
        sa.Column(
            "cost_basis",
            money,
            sa.CheckConstraint("cost_basis >= 0", name="basis"),
            nullable=False,
            server_default="0",
        ),
    )
    op.execute("UPDATE paper_positions SET cost_basis = round(quantity * average_cost, 4)")
    op.create_table(
        "portfolio_ledger",
        sa.Column("sequence", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Uuid, sa.ForeignKey("paper_accounts.id"), nullable=False),
        sa.Column("request_id", sa.Uuid, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("instrument_id", sa.Uuid, sa.ForeignKey("instruments.id")),
        sa.Column("price", money),
        sa.Column("cash_delta", money, nullable=False),
        sa.Column("reserved_cash_delta", money, nullable=False),
        sa.Column("shares_delta", shares, nullable=False),
        sa.Column("reserved_shares_delta", shares, nullable=False),
        sa.Column("basis_delta", money, nullable=False),
        sa.Column("realized_delta", money, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "request_id", name="portfolio_request"),
        sa.CheckConstraint(
            "kind IN ('OPEN','BUY','SELL','RESERVE_CASH','RELEASE_CASH',"
            "'RESERVE_SHARES','RELEASE_SHARES')",
            name="kind",
        ),
    )
    op.create_index("ix_ledger_account_sequence", "portfolio_ledger", ["account_id", "sequence"])
    if op.get_context().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION reject_portfolio_change() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'immutable portfolio ledger' USING ERRCODE = '23000';
            END; $$""")
        op.execute("""CREATE TRIGGER immutable_ledger BEFORE UPDATE OR DELETE OR TRUNCATE
            ON portfolio_ledger FOR EACH STATEMENT EXECUTE FUNCTION reject_portfolio_change()""")
    else:
        for action in ("UPDATE", "DELETE"):
            op.execute(f"""CREATE TRIGGER immutable_{action} BEFORE {action} ON portfolio_ledger
                BEGIN SELECT RAISE(ABORT, 'immutable portfolio ledger'); END""")


def downgrade() -> None:
    op.drop_table("portfolio_ledger")
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP FUNCTION reject_portfolio_change()")
    op.drop_column("paper_positions", "cost_basis")
    op.drop_column("paper_positions", "reserved_shares")
    op.drop_column("paper_accounts", "realized_pnl")
    op.drop_column("paper_accounts", "reserved_cash")
