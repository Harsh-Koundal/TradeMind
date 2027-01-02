"""Phase 11 single-user handoff interlock."""

import sqlalchemy as sa
from alembic import op

revision = "20270102_0010"
down_revision = "20270102_0009"


def upgrade() -> None:
    guard = op.create_table(
        "handoff_guard",
        sa.Column("slot", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("intent", sa.Uuid()),
        sa.Column("fingerprint", sa.String(64)),
        sa.Column("account_digest", sa.String(64)),
        sa.Column("expires", sa.DateTime(timezone=True)),
        sa.Column("unresolved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint("slot = 1", name="single_slot"),
    )
    op.bulk_insert(guard, [{"slot": 1}])


def downgrade() -> None:
    op.drop_table("handoff_guard")
