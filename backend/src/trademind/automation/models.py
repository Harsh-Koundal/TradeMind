"""Strict immutable Pydantic DTOs for Phase 8 automation, heartbeats, alerts, and reports."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AutomationRunState(StrEnum):
    """Operational state of the automated PAPER engine."""

    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    KILLED = "KILLED"


class AutomationJobType(StrEnum):
    """Categorized idempotent background jobs."""

    MARKET_DATA_SYNC = "MARKET_DATA_SYNC"
    PRE_OPEN_SYNC = "PRE_OPEN_SYNC"
    STRATEGY_CYCLE = "STRATEGY_CYCLE"
    ORDER_MONITOR = "ORDER_MONITOR"
    DAILY_REPORT = "DAILY_REPORT"
    RESTART_RECOVERY = "RESTART_RECOVERY"
    HEARTBEAT = "HEARTBEAT"


class AutomationJobStatus(StrEnum):
    """Lifecycle outcome for an automation job run."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


class WorkerRole(StrEnum):
    WORKER = "worker"
    BEAT = "beat"
    API = "api"


class WorkerStatus(StrEnum):
    ONLINE = "ONLINE"
    DEGRADED = "DEGRADED"
    OFFLINE = "OFFLINE"


class AlertSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertCategory(StrEnum):
    PENDING_ORDER = "PENDING_ORDER"
    OPEN_POSITION = "OPEN_POSITION"
    STALE_QUOTE = "STALE_QUOTE"
    WORKER_HEALTH = "WORKER_HEALTH"
    LOSS_LIMIT = "LOSS_LIMIT"
    RECOVERY = "RECOVERY"
    KILL_SWITCH = "KILL_SWITCH"


class AutomationBase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class ControlActionRequest(AutomationBase):
    reason: str = Field(default="Operator action", min_length=1, max_length=300)
    updated_by: str = Field(default="operator", min_length=1, max_length=64)


class ResumeRequest(ControlActionRequest):
    reset_kill_switch: bool = False


class ManualRunRequest(AutomationBase):
    force: bool = False


class DailyReportRequest(AutomationBase):
    report_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    force: bool = False


class AutomationStateView(AutomationBase):
    state: AutomationRunState
    execution_mode: Literal["PAPER"] = "PAPER"
    kill_switch_enabled: bool
    reason: str | None
    updated_by: str
    paused_at: datetime | None
    killed_at: datetime | None
    last_market_data_at: datetime | None
    last_cycle_at: datetime | None
    last_monitor_at: datetime | None
    last_daily_report_date: str | None
    updated_at: datetime


class AutomationJobView(AutomationBase):
    id: UUID
    idempotency_key: str
    job_type: AutomationJobType
    status: AutomationJobStatus
    execution_mode: Literal["PAPER"] = "PAPER"
    worker_name: str | None
    attempts: int
    scheduled_for: datetime
    started_at: datetime | None
    finished_at: datetime | None
    summary: dict[str, object]
    error_message: str | None


class WorkerHeartbeatView(AutomationBase):
    worker_name: str
    role: WorkerRole
    hostname: str
    pid: int
    status: WorkerStatus
    execution_mode: Literal["PAPER"] = "PAPER"
    last_heartbeat_at: datetime
    age_seconds: float
    metadata: dict[str, object]


class MonitoringAlertView(AutomationBase):
    id: UUID
    alert_key: str
    severity: AlertSeverity
    category: AlertCategory
    symbol: str | None
    message: str
    details: dict[str, object]
    acknowledged: bool
    created_at: datetime


class DailyReportView(AutomationBase):
    report_date: str
    timezone: str = "Asia/Kolkata"
    execution_mode: Literal["PAPER"] = "PAPER"
    generated_at: datetime
    summary: dict[str, object]


class RedisHealthView(AutomationBase):
    connected: bool
    detail: str


class AutomationStatusView(AutomationBase):
    execution_mode: Literal["PAPER"] = "PAPER"
    automation_enabled: bool
    ai_research_enabled: bool
    auto_execute_approved: bool
    timezone: str = "Asia/Kolkata"
    control: AutomationStateView
    redis: RedisHealthView
    nse_session: dict[str, object]
    workers: list[WorkerHeartbeatView]
    active_alert_count: int
    recent_jobs: list[AutomationJobView]
