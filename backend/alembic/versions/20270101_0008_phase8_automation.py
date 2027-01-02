"""Phase 8 automation, jobs, heartbeats, alerts, and daily reports schema.

Revision ID: 20270101_0008
Revises: 20270101_0007
Create Date: 2027-01-02 05:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20270101_0008"
down_revision: str | None = "20270101_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "automation_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("killed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_market_data_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_cycle_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_monitor_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_daily_report_date", sa.String(length=10), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_automation_state_singleton_row")),
        sa.CheckConstraint(
            "state IN ('RUNNING', 'PAUSED', 'KILLED')",
            name=op.f("ck_automation_state_valid_state"),
        ),
        sa.CheckConstraint(
            "execution_mode = 'PAPER'",
            name=op.f("ck_automation_state_paper_mode_only"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_automation_state")),
    )

    op.create_table(
        "automation_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("job_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("worker_name", sa.String(length=128), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "execution_mode = 'PAPER'",
            name=op.f("ck_automation_jobs_paper_mode_only"),
        ),
        sa.CheckConstraint(
            "job_type IN ('MARKET_DATA_SYNC', 'PRE_OPEN_SYNC', 'STRATEGY_CYCLE', "
            "'ORDER_MONITOR', 'DAILY_REPORT', 'RESTART_RECOVERY', 'HEARTBEAT')",
            name=op.f("ck_automation_jobs_valid_job_type"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'SKIPPED', 'FAILED')",
            name=op.f("ck_automation_jobs_valid_status"),
        ),
        sa.CheckConstraint(
            "attempts >= 0",
            name=op.f("ck_automation_jobs_attempts_non_negative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_automation_jobs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_automation_jobs_idempotency_key")),
    )
    op.create_index(
        "ix_automation_jobs_type_status",
        "automation_jobs",
        ["job_type", "status"],
        unique=False,
    )
    op.create_index(
        "ix_automation_jobs_started",
        "automation_jobs",
        ["started_at"],
        unique=False,
    )

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_name", sa.String(length=128), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("hostname", sa.String(length=128), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "role IN ('worker', 'beat', 'api')",
            name=op.f("ck_worker_heartbeats_valid_role"),
        ),
        sa.CheckConstraint(
            "status IN ('ONLINE', 'DEGRADED', 'OFFLINE')",
            name=op.f("ck_worker_heartbeats_valid_status"),
        ),
        sa.CheckConstraint(
            "execution_mode = 'PAPER'",
            name=op.f("ck_worker_heartbeats_paper_mode_only"),
        ),
        sa.PrimaryKeyConstraint("worker_name", name=op.f("pk_worker_heartbeats")),
    )

    op.create_table(
        "daily_reports",
        sa.Column("report_date", sa.String(length=10), nullable=False),
        sa.Column("timezone", sa.String(length=32), nullable=False),
        sa.Column("execution_mode", sa.String(length=16), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "execution_mode = 'PAPER'",
            name=op.f("ck_daily_reports_paper_mode_only"),
        ),
        sa.PrimaryKeyConstraint("report_date", name=op.f("pk_daily_reports")),
    )

    op.create_table(
        "monitoring_alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("alert_key", sa.String(length=128), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=True),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("acknowledged", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "severity IN ('INFO', 'WARNING', 'CRITICAL')",
            name=op.f("ck_monitoring_alerts_valid_severity"),
        ),
        sa.CheckConstraint(
            "category IN ('PENDING_ORDER', 'OPEN_POSITION', 'STALE_QUOTE', "
            "'WORKER_HEALTH', 'LOSS_LIMIT', 'RECOVERY', 'KILL_SWITCH')",
            name=op.f("ck_monitoring_alerts_valid_category"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_monitoring_alerts")),
        sa.UniqueConstraint("alert_key", name=op.f("uq_monitoring_alerts_alert_key")),
    )
    op.create_index(
        "ix_monitoring_alerts_created",
        "monitoring_alerts",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_monitoring_alerts_ack",
        "monitoring_alerts",
        ["acknowledged"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_monitoring_alerts_ack", table_name="monitoring_alerts")
    op.drop_index("ix_monitoring_alerts_created", table_name="monitoring_alerts")
    op.drop_table("monitoring_alerts")

    op.drop_table("daily_reports")

    op.drop_table("worker_heartbeats")

    op.drop_index("ix_automation_jobs_started", table_name="automation_jobs")
    op.drop_index("ix_automation_jobs_type_status", table_name="automation_jobs")
    op.drop_table("automation_jobs")

    op.drop_table("automation_state")
