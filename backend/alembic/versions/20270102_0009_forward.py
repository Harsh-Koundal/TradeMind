"""Phase 10 isolated forward tests."""

import sqlalchemy as sa
from alembic import op

revision = "20270102_0009"
down_revision = "20270101_0008"


def upgrade() -> None:
    op.create_table(
        "forward_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("instrument_id", sa.Uuid(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("plan", sa.String(), nullable=False),
    )
    op.create_table(
        "forward_sessions",
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("forward_runs.id"), primary_key=True),
        sa.Column("session_day", sa.String(10), primary_key=True),
        sa.Column("journal", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("forward_sessions")
    op.drop_table("forward_runs")
