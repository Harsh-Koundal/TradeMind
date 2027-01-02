"""Durable AI budget reservations."""

import sqlalchemy as sa
from alembic import op

revision = "20270101_0007"
down_revision = "20270101_0006"


def upgrade() -> None:
    op.create_table(
        "ai_usage",
        sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("reserved_micros", sa.BigInteger, nullable=False),
        sa.CheckConstraint("reserved_micros >= 0", name="usage_nonnegative"),
    )


def downgrade() -> None:
    op.drop_table("ai_usage")
