"""Core Phase 8 automation orchestration service (strictly PAPER mode only).

Uses a `sessionmaker[Session]` so every step (automation job tracking, market data,
research, AI evaluation, OMS order processing, portfolio snapshots) owns a clean,
non-overlapping database transaction on both PostgreSQL and SQLite.
"""

import logging
import os
import socket
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import redis
from sqlalchemy import desc, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from trademind.ai.contracts import ResearchRequest
from trademind.ai.gateway import Gateway, build_provider
from trademind.automation.locks import ping_redis, redis_job_lock, write_redis_heartbeat
from trademind.automation.models import (
    AlertCategory,
    AlertSeverity,
    AutomationJobStatus,
    AutomationJobType,
    AutomationJobView,
    AutomationRunState,
    AutomationStateView,
    AutomationStatusView,
    DailyReportView,
    MonitoringAlertView,
    WorkerHeartbeatView,
    WorkerRole,
    WorkerStatus,
)
from trademind.automation.scheduler import (
    build_idempotency_key,
    current_time_bucket,
    is_daily_report_due,
    is_market_data_window,
    is_pre_open_window,
    is_strategy_window,
    ist_date,
    to_ist,
    to_utc,
)
from trademind.core.config import Settings
from trademind.core.errors import AppError, ConflictError, NotFoundError
from trademind.core.logging import redact_text
from trademind.db.models import (
    AutomationJobRecord,
    AutomationStateRecord,
    DailyReportRecord,
    InstrumentRecord,
    MonitoringAlertRecord,
    PaperOrderRecord,
    SignalCandidateRecord,
    WorkerHeartbeatRecord,
)
from trademind.domain.enums import OrderSide, OrderType
from trademind.domain.orders import OrderRequest
from trademind.market_data.calendar import IST, NSEMarketCalendar
from trademind.research.models import SignalAction, SignalStatus
from trademind.services import ai_research, portfolio
from trademind.services.market_data import MarketDataService
from trademind.services.orders import ACTIVE as ACTIVE_ORDER_STATUSES
from trademind.services.orders import OrderManagementSystem
from trademind.services.research import ResearchService

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _insert_for_dialect(session: Session) -> Any:
    return sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert


def _to_job_view(rec: AutomationJobRecord) -> AutomationJobView:
    return AutomationJobView(
        id=rec.id,
        idempotency_key=rec.idempotency_key,
        job_type=AutomationJobType(rec.job_type),
        status=AutomationJobStatus(rec.status),
        execution_mode="PAPER",
        worker_name=rec.worker_name,
        attempts=rec.attempts,
        scheduled_for=to_utc(rec.scheduled_for),
        started_at=to_utc(rec.started_at) if rec.started_at else None,
        finished_at=to_utc(rec.finished_at) if rec.finished_at else None,
        summary=rec.summary or {},
        error_message=rec.error_message,
    )


def _to_alert_view(rec: MonitoringAlertRecord) -> MonitoringAlertView:
    return MonitoringAlertView(
        id=rec.id,
        alert_key=rec.alert_key,
        severity=AlertSeverity(rec.severity),
        category=AlertCategory(rec.category),
        symbol=rec.symbol,
        message=rec.message,
        details=rec.details or {},
        acknowledged=rec.acknowledged,
        created_at=to_utc(rec.created_at),
    )


def _to_report_view(rec: DailyReportRecord) -> DailyReportView:
    return DailyReportView(
        report_date=rec.report_date,
        timezone=rec.timezone,
        execution_mode="PAPER",
        generated_at=to_utc(rec.generated_at),
        summary=rec.summary or {},
    )


def _default_worker_name(role: str) -> str:
    return f"trademind-{role}@{socket.gethostname()}:{os.getpid()}"


class AutomationService:
    """Coordinates scheduled jobs, monitoring, kill switch, recovery, and reporting."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        settings: Settings,
        calendar: NSEMarketCalendar,
        market_data_service: MarketDataService,
        research_service: ResearchService,
        ai_gateway: Gateway | None = None,
        redis_client: redis.Redis | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._calendar = calendar
        self._market_data = market_data_service
        self._research = research_service
        self._ai_gateway = ai_gateway or Gateway(build_provider(settings))
        self._redis = redis_client

    # ------------------------------------------------------------------
    # Control state: pause / resume / emergency kill switch
    # ------------------------------------------------------------------

    def _ensure_state_row(self, session: Session) -> AutomationStateRecord:
        ins = _insert_for_dialect(session)
        stmt = (
            ins(AutomationStateRecord)
            .values(
                id=1,
                state=AutomationRunState.RUNNING.value,
                execution_mode="PAPER",
                updated_by="system",
                updated_at=_utc_now(),
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
        session.execute(stmt)
        session.flush()
        row = session.get(AutomationStateRecord, 1)
        assert row is not None
        return row

    def _kill_switch_enabled(self) -> bool:
        with self._session_factory() as db:
            return OrderManagementSystem(db, self._settings).switch()

    def get_control_state(self) -> AutomationStateView:
        with self._session_factory() as db, db.begin():
            row = self._ensure_state_row(db)
            state_data = {
                "state": AutomationRunState(row.state),
                "reason": row.reason,
                "updated_by": row.updated_by,
                "paused_at": to_utc(row.paused_at) if row.paused_at else None,
                "killed_at": to_utc(row.killed_at) if row.killed_at else None,
                "last_market_data_at": (
                    to_utc(row.last_market_data_at) if row.last_market_data_at else None
                ),
                "last_cycle_at": to_utc(row.last_cycle_at) if row.last_cycle_at else None,
                "last_monitor_at": to_utc(row.last_monitor_at) if row.last_monitor_at else None,
                "last_daily_report_date": row.last_daily_report_date,
                "updated_at": to_utc(row.updated_at),
            }
        kill_enabled = self._kill_switch_enabled()
        return AutomationStateView(kill_switch_enabled=kill_enabled, **state_data)

    def pause(self, *, reason: str, updated_by: str) -> AutomationStateView:
        now = _utc_now()
        with self._session_factory() as db, db.begin():
            row = self._ensure_state_row(db)
            if row.state == AutomationRunState.KILLED.value:
                raise ConflictError(
                    "Emergency kill switch is active; use kill-switch recovery to reset."
                )
            row.state = AutomationRunState.PAUSED.value
            row.reason = reason[:500]
            row.updated_by = updated_by[:64]
            row.paused_at = now
            row.updated_at = now
        logger.warning("Automation paused", extra={"reason": reason, "updated_by": updated_by})
        return self.get_control_state()

    def resume(
        self,
        *,
        reason: str,
        updated_by: str,
        reset_kill_switch: bool = False,
    ) -> AutomationStateView:
        now = _utc_now()
        with self._session_factory() as db, db.begin():
            row = self._ensure_state_row(db)
            is_killed = row.state == AutomationRunState.KILLED.value
        if (is_killed or self._kill_switch_enabled()) and not reset_kill_switch:
            raise ConflictError(
                "Emergency kill switch is active. Pass reset_kill_switch=true to resume."
            )
        if reset_kill_switch:
            with self._session_factory() as db:
                OrderManagementSystem(db, self._settings).switch(False)
        with self._session_factory() as db, db.begin():
            row = self._ensure_state_row(db)
            row.state = AutomationRunState.RUNNING.value
            row.reason = reason[:500]
            row.updated_by = updated_by[:64]
            row.paused_at = None
            row.killed_at = None
            row.updated_at = now
        logger.info("Automation resumed", extra={"reason": reason, "updated_by": updated_by})
        return self.get_control_state()

    def trigger_kill_switch(self, *, reason: str, updated_by: str) -> AutomationStateView:
        """Engage emergency stop: cancel active paper orders and halt automation."""
        now = _utc_now()
        # First cancel all active paper orders & release reservations via the OMS lock.
        with self._session_factory() as db:
            OrderManagementSystem(db, self._settings).switch(True)
        with self._session_factory() as db, db.begin():
            row = self._ensure_state_row(db)
            row.state = AutomationRunState.KILLED.value
            row.reason = reason[:500]
            row.updated_by = updated_by[:64]
            row.killed_at = now
            row.updated_at = now
            self._upsert_alert(
                db,
                alert_key=f"kill_switch:{now.strftime('%Y-%m-%dT%H:%M:%S')}",
                severity=AlertSeverity.CRITICAL,
                category=AlertCategory.KILL_SWITCH,
                symbol=None,
                message=f"Emergency kill switch engaged by {updated_by}: {reason}",
                details={"updated_by": updated_by, "reason": reason},
            )
        logger.critical(
            "Emergency kill switch engaged",
            extra={"reason": reason, "updated_by": updated_by},
        )
        return self.get_control_state()

    def _is_operational(self) -> tuple[bool, str | None]:
        state = self.get_control_state()
        if state.kill_switch_enabled or state.state == AutomationRunState.KILLED:
            return False, "KILLED"
        if state.state == AutomationRunState.PAUSED:
            return False, "PAUSED"
        return True, None

    # ------------------------------------------------------------------
    # Alerts & Heartbeats
    # ------------------------------------------------------------------

    def _upsert_alert(
        self,
        session: Session,
        *,
        alert_key: str,
        severity: AlertSeverity,
        category: AlertCategory,
        symbol: str | None,
        message: str,
        details: dict[str, object] | None = None,
    ) -> MonitoringAlertRecord:
        existing = session.scalar(
            select(MonitoringAlertRecord).where(MonitoringAlertRecord.alert_key == alert_key)
        )
        if existing is not None:
            return existing
        rec = MonitoringAlertRecord(
            id=uuid4(),
            alert_key=alert_key[:128],
            severity=severity.value,
            category=category.value,
            symbol=symbol.upper() if symbol else None,
            message=redact_text(message)[:500],
            details=details or {},
            acknowledged=False,
            created_at=_utc_now(),
        )
        session.add(rec)
        session.flush()
        return rec

    def list_alerts(
        self,
        *,
        severity: AlertSeverity | None = None,
        acknowledged: bool | None = None,
        limit: int = 50,
    ) -> list[MonitoringAlertView]:
        with self._session_factory() as db:
            stmt = select(MonitoringAlertRecord).order_by(desc(MonitoringAlertRecord.created_at))
            if severity is not None:
                stmt = stmt.where(MonitoringAlertRecord.severity == severity.value)
            if acknowledged is not None:
                stmt = stmt.where(MonitoringAlertRecord.acknowledged.is_(acknowledged))
            rows = list(db.scalars(stmt.limit(limit)))
            return [_to_alert_view(r) for r in rows]

    def acknowledge_alert(self, alert_id: UUID) -> MonitoringAlertView:
        with self._session_factory() as db, db.begin():
            rec = db.get(MonitoringAlertRecord, alert_id)
            if rec is None:
                raise NotFoundError(f"Monitoring alert {alert_id} not found.")
            rec.acknowledged = True
            db.flush()
            return _to_alert_view(rec)

    def record_heartbeat(
        self,
        *,
        role: WorkerRole,
        worker_name: str | None = None,
        status: WorkerStatus = WorkerStatus.ONLINE,
        metadata: dict[str, object] | None = None,
        now_utc: datetime | None = None,
    ) -> WorkerHeartbeatView:
        now = to_utc(now_utc)
        resolved_name = (worker_name or _default_worker_name(role.value))[:128]
        hostname = socket.gethostname()[:128]
        pid = os.getpid()
        meta = dict(metadata or {})

        with self._session_factory() as db, db.begin():
            ins = _insert_for_dialect(db)
            stmt = ins(WorkerHeartbeatRecord).values(
                worker_name=resolved_name,
                role=role.value,
                hostname=hostname,
                pid=pid,
                status=status.value,
                execution_mode="PAPER",
                last_heartbeat_at=now,
                metadata_json=meta,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["worker_name"],
                set_={
                    "role": role.value,
                    "hostname": hostname,
                    "pid": pid,
                    "status": status.value,
                    "last_heartbeat_at": now,
                    "metadata_json": meta,
                },
            )
            db.execute(stmt)

        write_redis_heartbeat(
            self._redis,
            worker_name=resolved_name,
            role=role.value,
            ttl_seconds=self._settings.AUTOMATION_HEARTBEAT_TTL_SECONDS,
            metadata=meta,
        )
        return WorkerHeartbeatView(
            worker_name=resolved_name,
            role=role,
            hostname=hostname,
            pid=pid,
            status=status,
            execution_mode="PAPER",
            last_heartbeat_at=now,
            age_seconds=0.0,
            metadata=meta,
        )

    def list_heartbeats(self, *, now_utc: datetime | None = None) -> list[WorkerHeartbeatView]:
        now = to_utc(now_utc)
        ttl = self._settings.AUTOMATION_HEARTBEAT_TTL_SECONDS
        with self._session_factory() as db:
            rows = list(
                db.scalars(
                    select(WorkerHeartbeatRecord).order_by(WorkerHeartbeatRecord.worker_name)
                )
            )
            views: list[WorkerHeartbeatView] = []
            for rec in rows:
                hb_utc = to_utc(rec.last_heartbeat_at)
                age = max(0.0, (now - hb_utc).total_seconds())
                effective_status = WorkerStatus(rec.status)
                if age > ttl and effective_status != WorkerStatus.OFFLINE:
                    effective_status = WorkerStatus.OFFLINE
                views.append(
                    WorkerHeartbeatView(
                        worker_name=rec.worker_name,
                        role=WorkerRole(rec.role),
                        hostname=rec.hostname,
                        pid=rec.pid,
                        status=effective_status,
                        execution_mode="PAPER",
                        last_heartbeat_at=hb_utc,
                        age_seconds=round(age, 2),
                        metadata=rec.metadata_json or {},
                    )
                )
            return views

    # ------------------------------------------------------------------
    # Idempotent job lifecycle & restart recovery
    # ------------------------------------------------------------------

    def claim_job(
        self,
        *,
        idempotency_key: str,
        job_type: AutomationJobType,
        scheduled_for: datetime,
        worker_name: str | None = None,
    ) -> tuple[UUID, bool]:
        """Atomically claim a job by idempotency key.

        Returns `(job_id, should_execute)`. Completed or actively running jobs
        are skipped idempotently; previously FAILED jobs are reclaimed for retry.
        """
        now = _utc_now()
        sched = to_utc(scheduled_for)
        with self._session_factory() as db, db.begin():
            ins = _insert_for_dialect(db)
            stmt = (
                ins(AutomationJobRecord)
                .values(
                    id=uuid4(),
                    idempotency_key=idempotency_key[:128],
                    job_type=job_type.value,
                    status=AutomationJobStatus.RUNNING.value,
                    execution_mode="PAPER",
                    worker_name=worker_name,
                    attempts=1,
                    scheduled_for=sched,
                    started_at=now,
                    summary={},
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(AutomationJobRecord.id)
            )
            created_id = db.scalar(stmt)
            if created_id is not None:
                return created_id, True

            existing = db.scalar(
                select(AutomationJobRecord)
                .where(AutomationJobRecord.idempotency_key == idempotency_key[:128])
                .with_for_update()
            )
            assert existing is not None
            if existing.status == AutomationJobStatus.FAILED.value:
                existing.status = AutomationJobStatus.RUNNING.value
                existing.attempts += 1
                existing.worker_name = worker_name
                existing.started_at = now
                existing.finished_at = None
                existing.error_message = None
                return existing.id, True
            return existing.id, False

    def finish_job(
        self,
        job_id: UUID,
        *,
        status: AutomationJobStatus,
        summary: dict[str, object] | None = None,
        error_message: str | None = None,
    ) -> AutomationJobView:
        now = _utc_now()
        with self._session_factory() as db, db.begin():
            rec = db.get(AutomationJobRecord, job_id)
            assert rec is not None
            rec.status = status.value
            rec.finished_at = now
            if summary is not None:
                rec.summary = summary
            rec.error_message = redact_text(error_message)[:500] if error_message else None
            db.flush()
            return _to_job_view(rec)

    def _record_skipped_job(
        self,
        *,
        idempotency_key: str,
        job_type: AutomationJobType,
        scheduled_for: datetime,
        reason: str,
        worker_name: str | None = None,
    ) -> AutomationJobView:
        job_id, should_run = self.claim_job(
            idempotency_key=idempotency_key,
            job_type=job_type,
            scheduled_for=scheduled_for,
            worker_name=worker_name,
        )
        if not should_run:
            return self.get_job(job_id)
        return self.finish_job(
            job_id,
            status=AutomationJobStatus.SKIPPED,
            summary={"skipped": True, "reason": reason},
        )

    def get_job(self, job_id: UUID) -> AutomationJobView:
        with self._session_factory() as db:
            rec = db.get(AutomationJobRecord, job_id)
            if rec is None:
                raise NotFoundError(f"Automation job {job_id} not found.")
            return _to_job_view(rec)

    def list_jobs(
        self,
        *,
        job_type: AutomationJobType | None = None,
        status: AutomationJobStatus | None = None,
        limit: int = 50,
    ) -> list[AutomationJobView]:
        with self._session_factory() as db:
            stmt = select(AutomationJobRecord).order_by(
                desc(AutomationJobRecord.scheduled_for),
                desc(AutomationJobRecord.started_at),
            )
            if job_type is not None:
                stmt = stmt.where(AutomationJobRecord.job_type == job_type.value)
            if status is not None:
                stmt = stmt.where(AutomationJobRecord.status == status.value)
            rows = list(db.scalars(stmt.limit(limit)))
            return [_to_job_view(r) for r in rows]

    def recover_stale_jobs(
        self,
        *,
        stale_after_minutes: int | None = None,
        now_utc: datetime | None = None,
    ) -> dict[str, object]:
        """Recover orphaned RUNNING jobs and mark expired worker heartbeats OFFLINE."""
        now = to_utc(now_utc)
        threshold_minutes = (
            stale_after_minutes
            if stale_after_minutes is not None
            else self._settings.AUTOMATION_STALE_JOB_MINUTES
        )
        job_cutoff = now - timedelta(minutes=threshold_minutes)
        hb_cutoff = now - timedelta(seconds=self._settings.AUTOMATION_HEARTBEAT_TTL_SECONDS)
        recovered_jobs: list[str] = []
        offline_workers: list[str] = []

        with self._session_factory() as db, db.begin():
            stale_jobs = list(
                db.scalars(
                    select(AutomationJobRecord).where(
                        AutomationJobRecord.status == AutomationJobStatus.RUNNING.value,
                        AutomationJobRecord.started_at < job_cutoff,
                    )
                )
            )
            for job in stale_jobs:
                job.status = AutomationJobStatus.FAILED.value
                job.finished_at = now
                job.error_message = (
                    f"Recovered orphaned RUNNING job older than {threshold_minutes} minutes."
                )
                recovered_jobs.append(job.idempotency_key)
                self._upsert_alert(
                    db,
                    alert_key=f"recovery:{job.id}",
                    severity=AlertSeverity.WARNING,
                    category=AlertCategory.RECOVERY,
                    symbol=None,
                    message=f"Recovered stale job {job.job_type} ({job.idempotency_key}).",
                    details={"job_id": str(job.id), "job_type": job.job_type},
                )

            stale_workers = list(
                db.scalars(
                    select(WorkerHeartbeatRecord).where(
                        WorkerHeartbeatRecord.status != WorkerStatus.OFFLINE.value,
                        WorkerHeartbeatRecord.last_heartbeat_at < hb_cutoff,
                    )
                )
            )
            for worker in stale_workers:
                worker.status = WorkerStatus.OFFLINE.value
                offline_workers.append(worker.worker_name)
                self._upsert_alert(
                    db,
                    alert_key=(
                        f"worker_offline:{worker.worker_name}:{now.strftime('%Y-%m-%dT%H')}"
                    ),
                    severity=AlertSeverity.WARNING,
                    category=AlertCategory.WORKER_HEALTH,
                    symbol=None,
                    message=f"Worker heartbeat expired: {worker.worker_name}.",
                    details={
                        "worker_name": worker.worker_name,
                        "role": worker.role,
                        "last_heartbeat_at": to_utc(worker.last_heartbeat_at).isoformat(),
                    },
                )

        return {
            "recovered_jobs_count": len(recovered_jobs),
            "recovered_job_keys": recovered_jobs,
            "offline_workers_count": len(offline_workers),
            "offline_workers": offline_workers,
        }

    # ------------------------------------------------------------------
    # Scheduled Jobs
    # ------------------------------------------------------------------

    def run_market_data_sync(
        self,
        *,
        force: bool = False,
        pre_open: bool = False,
        now_utc: datetime | None = None,
        worker_name: str | None = None,
    ) -> AutomationJobView:
        """Fetch fresh instruments (if empty/pre-open), quotes, and historical candles."""
        now = to_utc(now_utc)
        job_type = (
            AutomationJobType.PRE_OPEN_SYNC if pre_open else AutomationJobType.MARKET_DATA_SYNC
        )
        bucket = (
            now
            if pre_open
            else current_time_bucket(now, self._settings.AUTOMATION_MARKET_DATA_INTERVAL_SECONDS)
        )
        suffix = "manual" if force else None
        idem_key = build_idempotency_key(
            job_type,
            bucket,
            suffix=f"{suffix}:{uuid4().hex[:8]}" if force else suffix,
        )

        operational, stop_reason = self._is_operational()
        if not operational and not force:
            return self._record_skipped_job(
                idempotency_key=idem_key,
                job_type=job_type,
                scheduled_for=bucket,
                reason=f"Engine state is {stop_reason}.",
                worker_name=worker_name,
            )

        if not force:
            in_window = (
                is_pre_open_window(
                    self._calendar,
                    now,
                    hour_ist=self._settings.AUTOMATION_PRE_OPEN_SYNC_HOUR_IST,
                    minute_ist=self._settings.AUTOMATION_PRE_OPEN_SYNC_MINUTE_IST,
                )
                if pre_open
                else is_market_data_window(self._calendar, now)
            )
            if not in_window:
                return self._record_skipped_job(
                    idempotency_key=idem_key,
                    job_type=job_type,
                    scheduled_for=bucket,
                    reason="Outside NSE market-data schedule window (Asia/Kolkata).",
                    worker_name=worker_name,
                )

        with redis_job_lock(
            self._redis,
            f"market_data:{job_type.value}",
            ttl_seconds=self._settings.AUTOMATION_LOCK_TTL_SECONDS,
        ) as acquired:
            if not acquired:
                return self._record_skipped_job(
                    idempotency_key=f"{idem_key}:locked",
                    job_type=job_type,
                    scheduled_for=bucket,
                    reason="Another worker currently holds the market-data lock.",
                    worker_name=worker_name,
                )

            job_id, should_run = self.claim_job(
                idempotency_key=idem_key,
                job_type=job_type,
                scheduled_for=bucket,
                worker_name=worker_name,
            )
            if not should_run:
                return self.get_job(job_id)

            try:
                exchange = self._settings.AUTOMATION_EXCHANGE.upper()
                symbols = list(self._settings.AUTOMATION_SYMBOLS)
                summary: dict[str, object] = {
                    "exchange": exchange,
                    "symbols": symbols,
                    "candles_inserted": 0,
                    "candles_updated": 0,
                    "quotes_stored": 0,
                    "errors": [],
                }
                errors: list[str] = []

                with self._session_factory() as db:
                    inst_count = self._market_data.count_instruments(db)
                    if pre_open or inst_count == 0:
                        inst_res = self._market_data.sync_instruments(db, exchange=exchange)
                        summary["instruments_synced"] = inst_res["fetched_count"]

                if not pre_open and symbols:
                    start_utc = now - timedelta(days=self._settings.AUTOMATION_CANDLE_LOOKBACK_DAYS)
                    inserted_total = 0
                    updated_total = 0
                    for sym in symbols:
                        try:
                            with self._session_factory() as db:
                                res: dict[str, Any] = self._market_data.sync_historical_candles(
                                    db,
                                    symbol=sym,
                                    exchange=exchange,
                                    interval=self._settings.AUTOMATION_INTERVAL,
                                    start_utc=start_utc,
                                    end_utc=now,
                                )
                                inserted_total += int(res["inserted_count"])
                                updated_total += int(res["updated_count"])
                        except AppError as exc:
                            errors.append(f"{sym}: {exc.code}")
                    summary["candles_inserted"] = inserted_total
                    summary["candles_updated"] = updated_total

                    try:
                        with self._session_factory() as db:
                            q_res: dict[str, Any] = self._market_data.refresh_quotes(
                                db,
                                symbols=symbols,
                                exchange=exchange,
                            )
                            summary["quotes_stored"] = int(q_res["stored_count"])
                    except AppError as exc:
                        errors.append(f"quotes: {exc.code}")

                summary["errors"] = errors
                with self._session_factory() as db, db.begin():
                    state = self._ensure_state_row(db)
                    state.last_market_data_at = now
                    state.updated_at = now

                return self.finish_job(
                    job_id,
                    status=AutomationJobStatus.SUCCEEDED,
                    summary=summary,
                    error_message="; ".join(errors) if errors else None,
                )
            except Exception as exc:
                self.finish_job(
                    job_id,
                    status=AutomationJobStatus.FAILED,
                    error_message=str(exc),
                )
                raise

    def run_strategy_cycle(
        self,
        *,
        force: bool = False,
        now_utc: datetime | None = None,
        worker_name: str | None = None,
    ) -> AutomationJobView:
        """Evaluate strategies on completed candles, optional AI, and approved PAPER orders."""
        now = to_utc(now_utc)
        bucket = current_time_bucket(now, self._settings.AUTOMATION_CYCLE_INTERVAL_SECONDS)
        idem_key = build_idempotency_key(
            AutomationJobType.STRATEGY_CYCLE,
            bucket,
            suffix=f"manual:{uuid4().hex[:8]}" if force else None,
        )

        operational, stop_reason = self._is_operational()
        if not operational:
            return self._record_skipped_job(
                idempotency_key=idem_key,
                job_type=AutomationJobType.STRATEGY_CYCLE,
                scheduled_for=bucket,
                reason=f"Engine state is {stop_reason}.",
                worker_name=worker_name,
            )

        if not force and not is_strategy_window(self._calendar, now):
            return self._record_skipped_job(
                idempotency_key=idem_key,
                job_type=AutomationJobType.STRATEGY_CYCLE,
                scheduled_for=bucket,
                reason="Outside NSE continuous trading session (09:15-15:30 IST).",
                worker_name=worker_name,
            )

        with redis_job_lock(
            self._redis,
            "strategy_cycle",
            ttl_seconds=self._settings.AUTOMATION_LOCK_TTL_SECONDS,
        ) as acquired:
            if not acquired:
                return self._record_skipped_job(
                    idempotency_key=f"{idem_key}:locked",
                    job_type=AutomationJobType.STRATEGY_CYCLE,
                    scheduled_for=bucket,
                    reason="Another worker currently holds the strategy cycle lock.",
                    worker_name=worker_name,
                )

            job_id, should_run = self.claim_job(
                idempotency_key=idem_key,
                job_type=AutomationJobType.STRATEGY_CYCLE,
                scheduled_for=bucket,
                worker_name=worker_name,
            )
            if not should_run:
                return self.get_job(job_id)

            try:
                exchange = self._settings.AUTOMATION_EXCHANGE.upper()
                interval = self._settings.AUTOMATION_INTERVAL
                strategy_id = self._settings.AUTOMATION_STRATEGY_ID
                ist_day = ist_date(now).isoformat()

                signals_evaluated = 0
                actionable_signals = 0
                ai_evaluated = 0
                ai_agreements = 0
                orders_submitted = 0
                orders_skipped = 0
                errors: list[str] = []

                for sym in self._settings.AUTOMATION_SYMBOLS:
                    try:
                        with self._session_factory() as db:
                            candidate = self._research.evaluate_strategy(
                                db,
                                strategy_id=strategy_id,
                                symbol=sym,
                                exchange=exchange,
                                interval=interval,
                                as_of_utc=now,
                                benchmark_symbol=self._settings.AUTOMATION_BENCHMARK_SYMBOL,
                                persist=True,
                            )
                        signals_evaluated += 1
                    except AppError as exc:
                        errors.append(f"{sym}: {exc.code}")
                        continue

                    if (
                        candidate.status != SignalStatus.ACTIVE
                        or candidate.action == SignalAction.HOLD
                    ):
                        continue

                    actionable_signals += 1
                    approved_action: SignalAction | None = None
                    order_expiry = candidate.expires_at

                    if self._settings.AUTOMATION_AI_RESEARCH_ENABLED:
                        ai_req = ResearchRequest(
                            symbol=sym,
                            exchange=exchange,
                            interval=interval,
                            strategy_id=strategy_id,
                            quantity=self._settings.AUTOMATION_ORDER_QUANTITY,
                        )
                        try:
                            with self._session_factory() as db:
                                decision = ai_research.evaluate(
                                    db,
                                    self._settings,
                                    self._ai_gateway,
                                    ai_req,
                                )
                            ai_evaluated += 1
                            if decision.action != "HOLD" and decision.risk_status == "PASSED":
                                ai_agreements += 1
                                approved_action = SignalAction(decision.action)
                                order_expiry = decision.expires_at or order_expiry
                        except AppError as exc:
                            errors.append(f"{sym}:ai:{exc.code}")
                    else:
                        approved_action = candidate.action

                    if (
                        self._settings.AUTOMATION_AUTO_EXECUTE_APPROVED
                        and approved_action in {SignalAction.BUY, SignalAction.SELL}
                    ):
                        with self._session_factory() as db:
                            inst = db.scalar(
                                select(InstrumentRecord).where(
                                    InstrumentRecord.exchange == exchange,
                                    InstrumentRecord.symbol == sym,
                                )
                            )
                        if inst is None:
                            orders_skipped += 1
                            continue
                        client_order_id = (
                            f"auto-{ist_day}-{sym}-{candidate.config_hash[:8]}"
                            f"-{approved_action.value}"
                        )[:64]
                        req = OrderRequest(
                            client_order_id=client_order_id,
                            instrument_id=inst.id,
                            side=OrderSide(approved_action.value),
                            order_type=OrderType.MARKET,
                            quantity=self._settings.AUTOMATION_ORDER_QUANTITY,
                            expires_at=order_expiry,
                        )
                        try:
                            with self._session_factory() as db:
                                OrderManagementSystem(db, self._settings).submit(req)
                            orders_submitted += 1
                        except AppError as exc:
                            # Duplicate client_order_id or risk rejection is expected & safe.
                            orders_skipped += 1
                            if exc.message != "DUPLICATE_ORDER":
                                errors.append(f"{sym}:order:{exc.message}")

                with self._session_factory() as db, db.begin():
                    state = self._ensure_state_row(db)
                    state.last_cycle_at = now
                    state.updated_at = now

                return self.finish_job(
                    job_id,
                    status=AutomationJobStatus.SUCCEEDED,
                    summary={
                        "strategy_id": strategy_id,
                        "signals_evaluated": signals_evaluated,
                        "actionable_signals": actionable_signals,
                        "ai_research_enabled": self._settings.AUTOMATION_AI_RESEARCH_ENABLED,
                        "ai_evaluated": ai_evaluated,
                        "ai_agreements": ai_agreements,
                        "auto_execute_approved": self._settings.AUTOMATION_AUTO_EXECUTE_APPROVED,
                        "paper_orders_submitted": orders_submitted,
                        "paper_orders_skipped": orders_skipped,
                        "errors": errors,
                    },
                    error_message="; ".join(errors) if errors else None,
                )
            except Exception as exc:
                self.finish_job(
                    job_id,
                    status=AutomationJobStatus.FAILED,
                    error_message=str(exc),
                )
                raise

    def run_order_monitor(
        self,
        *,
        force: bool = False,
        now_utc: datetime | None = None,
        worker_name: str | None = None,
    ) -> AutomationJobView:
        """Independently monitor pending paper orders and open paper positions."""
        now = to_utc(now_utc)
        bucket = current_time_bucket(now, self._settings.AUTOMATION_MONITOR_INTERVAL_SECONDS)
        idem_key = build_idempotency_key(
            AutomationJobType.ORDER_MONITOR,
            bucket,
            suffix=f"manual:{uuid4().hex[:8]}" if force else None,
        )

        with redis_job_lock(
            self._redis,
            "order_monitor",
            ttl_seconds=min(60, self._settings.AUTOMATION_LOCK_TTL_SECONDS),
        ) as acquired:
            if not acquired:
                return self._record_skipped_job(
                    idempotency_key=f"{idem_key}:locked",
                    job_type=AutomationJobType.ORDER_MONITOR,
                    scheduled_for=bucket,
                    reason="Another worker holds the order monitor lock.",
                    worker_name=worker_name,
                )

            job_id, should_run = self.claim_job(
                idempotency_key=idem_key,
                job_type=AutomationJobType.ORDER_MONITOR,
                scheduled_for=bucket,
                worker_name=worker_name,
            )
            if not should_run:
                return self.get_job(job_id)

            try:
                kill_enabled = self._kill_switch_enabled()
                processed_count = 0
                pending_count = 0
                alerts_created = 0

                if not kill_enabled:
                    with self._session_factory() as db:
                        remaining = OrderManagementSystem(db, self._settings).process()
                        pending_count = len(remaining)
                        processed_count = pending_count
                else:
                    with self._session_factory() as db:
                        pending_count = int(
                            db.scalar(
                                select(func.count())
                                .select_from(PaperOrderRecord)
                                .where(PaperOrderRecord.status.in_(ACTIVE_ORDER_STATUSES))
                            )
                            or 0
                        )

                with self._session_factory() as db:
                    port = portfolio.snapshot(db, self._settings)

                max_age = timedelta(minutes=self._settings.AUTOMATION_PENDING_ORDER_MAX_AGE_MINUTES)
                quote_max_age = timedelta(seconds=self._settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS)
                loss_alert_pct = self._settings.AUTOMATION_POSITION_LOSS_ALERT_PCT

                with self._session_factory() as db, db.begin():
                    pending_rows = list(
                        db.execute(
                            select(PaperOrderRecord, InstrumentRecord.symbol)
                            .join(
                                InstrumentRecord,
                                InstrumentRecord.id == PaperOrderRecord.instrument_id,
                            )
                            .where(
                                PaperOrderRecord.status.in_(ACTIVE_ORDER_STATUSES),
                                PaperOrderRecord.expires_at.is_not(None),
                            )
                        ).all()
                    )
                    for order, sym in pending_rows:
                        age = now - to_utc(order.created_at)
                        if age >= max_age:
                            before = db.scalar(
                                select(MonitoringAlertRecord.id).where(
                                    MonitoringAlertRecord.alert_key == f"pending_old:{order.id}"
                                )
                            )
                            self._upsert_alert(
                                db,
                                alert_key=f"pending_old:{order.id}",
                                severity=AlertSeverity.WARNING,
                                category=AlertCategory.PENDING_ORDER,
                                symbol=sym,
                                message=(
                                    f"Pending PAPER order {order.client_order_id} ({sym}) "
                                    f"open for {int(age.total_seconds() // 60)}m."
                                ),
                                details={"order_id": str(order.id), "status": order.status},
                            )
                            if before is None:
                                alerts_created += 1

                    # Open position health: stale quote mark & drawdown warning.
                    in_session = is_strategy_window(self._calendar, now)
                    for pos in port.positions:
                        if pos.quote_fetched_at is None or (
                            in_session and (now - to_utc(pos.quote_fetched_at)) > quote_max_age
                        ):
                            key = (
                                f"stale_pos:{pos.symbol}:{now.strftime('%Y-%m-%dT%H')}"
                            )
                            before = db.scalar(
                                select(MonitoringAlertRecord.id).where(
                                    MonitoringAlertRecord.alert_key == key
                                )
                            )
                            self._upsert_alert(
                                db,
                                alert_key=key,
                                severity=AlertSeverity.WARNING,
                                category=AlertCategory.STALE_QUOTE,
                                symbol=pos.symbol,
                                message=f"Open PAPER position {pos.symbol} lacks a fresh quote.",
                                details={"quantity": str(pos.quantity)},
                            )
                            if before is None:
                                alerts_created += 1

                        if pos.cost_basis > Decimal("0") and pos.unrealized_pnl < Decimal("0"):
                            loss_pct = (abs(pos.unrealized_pnl) / pos.cost_basis) * Decimal("100")
                            if loss_pct >= loss_alert_pct:
                                key = f"pos_loss:{pos.symbol}:{ist_date(now).isoformat()}"
                                before = db.scalar(
                                    select(MonitoringAlertRecord.id).where(
                                        MonitoringAlertRecord.alert_key == key
                                    )
                                )
                                self._upsert_alert(
                                    db,
                                    alert_key=key,
                                    severity=AlertSeverity.CRITICAL,
                                    category=AlertCategory.OPEN_POSITION,
                                    symbol=pos.symbol,
                                    message=(
                                        f"Open PAPER position {pos.symbol} unrealized loss "
                                        f"{loss_pct.quantize(Decimal('0.01'))}% exceeds threshold."
                                    ),
                                    details={
                                        "unrealized_pnl": str(pos.unrealized_pnl),
                                        "cost_basis": str(pos.cost_basis),
                                    },
                                )
                                if before is None:
                                    alerts_created += 1

                    total_pnl = port.realized_pnl + port.unrealized_pnl
                    if total_pnl <= -self._settings.PAPER_MAX_LOSS_INR:
                        key = f"loss_limit:{ist_date(now).isoformat()}"
                        before = db.scalar(
                            select(MonitoringAlertRecord.id).where(
                                MonitoringAlertRecord.alert_key == key
                            )
                        )
                        self._upsert_alert(
                            db,
                            alert_key=key,
                            severity=AlertSeverity.CRITICAL,
                            category=AlertCategory.LOSS_LIMIT,
                            symbol=None,
                            message=(
                                f"Paper account total PnL ({total_pnl}) breached "
                                f"max loss limit (-{self._settings.PAPER_MAX_LOSS_INR})."
                            ),
                            details={"total_pnl": str(total_pnl)},
                        )
                        if before is None:
                            alerts_created += 1

                    state = self._ensure_state_row(db)
                    state.last_monitor_at = now
                    state.updated_at = now

                return self.finish_job(
                    job_id,
                    status=AutomationJobStatus.SUCCEEDED,
                    summary={
                        "kill_switch_enabled": kill_enabled,
                        "pending_orders": pending_count,
                        "processed_orders": processed_count,
                        "open_positions": len(port.positions),
                        "equity": str(port.equity),
                        "unrealized_pnl": str(port.unrealized_pnl),
                        "realized_pnl": str(port.realized_pnl),
                        "alerts_created": alerts_created,
                    },
                )
            except Exception as exc:
                self.finish_job(
                    job_id,
                    status=AutomationJobStatus.FAILED,
                    error_message=str(exc),
                )
                raise

    def generate_daily_report(
        self,
        *,
        report_date: str | None = None,
        force: bool = False,
        now_utc: datetime | None = None,
        worker_name: str | None = None,
    ) -> DailyReportView:
        """Generate an idempotent daily operational & PAPER portfolio report in IST."""
        now = to_utc(now_utc)
        target_date = report_date or ist_date(now).isoformat()

        if (
            not force
            and report_date is None
            and not is_daily_report_due(
                self._calendar,
                now,
                hour_ist=self._settings.AUTOMATION_DAILY_REPORT_HOUR_IST,
                minute_ist=self._settings.AUTOMATION_DAILY_REPORT_MINUTE_IST,
            )
        ):
            raise ConflictError("Daily report is not due yet for the current NSE session (IST).")

        with self._session_factory() as db:
            existing = db.get(DailyReportRecord, target_date)
            if existing is not None and not force:
                return _to_report_view(existing)

        day_start_ist = datetime.fromisoformat(f"{target_date}T00:00:00").replace(tzinfo=IST)
        day_end_ist = day_start_ist + timedelta(days=1)
        start_utc = day_start_ist.astimezone(UTC)
        end_utc = day_end_ist.astimezone(UTC)

        with self._session_factory() as db:
            port = portfolio.snapshot(db, self._settings)
        control = self.get_control_state()

        with self._session_factory() as db:
            order_rows = list(
                db.execute(
                    select(PaperOrderRecord.status, func.count())
                    .where(
                        PaperOrderRecord.created_at >= start_utc,
                        PaperOrderRecord.created_at < end_utc,
                    )
                    .group_by(PaperOrderRecord.status)
                ).all()
            )
            orders_by_status = {str(status): int(count) for status, count in order_rows}

            signal_rows = list(
                db.execute(
                    select(SignalCandidateRecord.action, func.count())
                    .where(
                        SignalCandidateRecord.as_of_time >= start_utc,
                        SignalCandidateRecord.as_of_time < end_utc,
                    )
                    .group_by(SignalCandidateRecord.action)
                ).all()
            )
            signals_by_action = {str(action): int(count) for action, count in signal_rows}

            job_rows = list(
                db.execute(
                    select(AutomationJobRecord.status, func.count())
                    .where(
                        AutomationJobRecord.scheduled_for >= start_utc,
                        AutomationJobRecord.scheduled_for < end_utc,
                    )
                    .group_by(AutomationJobRecord.status)
                ).all()
            )
            jobs_by_status = {str(status): int(count) for status, count in job_rows}

            alert_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(MonitoringAlertRecord)
                    .where(
                        MonitoringAlertRecord.created_at >= start_utc,
                        MonitoringAlertRecord.created_at < end_utc,
                    )
                )
                or 0
            )

        summary: dict[str, object] = {
            "report_date": target_date,
            "timezone": "Asia/Kolkata",
            "execution_mode": "PAPER",
            "automation_state": control.state.value,
            "kill_switch_enabled": control.kill_switch_enabled,
            "portfolio": {
                "starting_capital": str(port.starting_capital),
                "equity": str(port.equity),
                "available_cash": str(port.available_cash),
                "reserved_cash": str(port.reserved_cash),
                "realized_pnl": str(port.realized_pnl),
                "unrealized_pnl": str(port.unrealized_pnl),
                "open_positions": len(port.positions),
            },
            "orders_by_status": orders_by_status,
            "signals_by_action": signals_by_action,
            "jobs_by_status": jobs_by_status,
            "alerts_count": alert_count,
            "generated_by": worker_name or "api",
        }

        with self._session_factory() as db, db.begin():
            ins = _insert_for_dialect(db)
            stmt = ins(DailyReportRecord).values(
                report_date=target_date,
                timezone="Asia/Kolkata",
                execution_mode="PAPER",
                generated_at=now,
                summary=summary,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["report_date"],
                set_={"generated_at": now, "summary": summary},
            )
            db.execute(stmt)
            state = self._ensure_state_row(db)
            state.last_daily_report_date = target_date
            state.updated_at = now
            saved = db.get(DailyReportRecord, target_date)
            assert saved is not None
            return _to_report_view(saved)

    def list_daily_reports(self, *, limit: int = 30) -> list[DailyReportView]:
        with self._session_factory() as db:
            rows = list(
                db.scalars(
                    select(DailyReportRecord)
                    .order_by(desc(DailyReportRecord.report_date))
                    .limit(limit)
                )
            )
            return [_to_report_view(r) for r in rows]

    def get_daily_report(self, report_date: str) -> DailyReportView:
        with self._session_factory() as db:
            rec = db.get(DailyReportRecord, report_date)
            if rec is None:
                raise NotFoundError(f"Daily report for {report_date} not found.")
            return _to_report_view(rec)

    def get_status(self, *, now_utc: datetime | None = None) -> AutomationStatusView:
        now = to_utc(now_utc)
        control = self.get_control_state()
        redis_health = ping_redis(self._redis)
        session_info = self._calendar.session_status(now)
        workers = self.list_heartbeats(now_utc=now)
        recent_jobs = self.list_jobs(limit=20)
        with self._session_factory() as db:
            unack = int(
                db.scalar(
                    select(func.count())
                    .select_from(MonitoringAlertRecord)
                    .where(MonitoringAlertRecord.acknowledged.is_(False))
                )
                or 0
            )
        return AutomationStatusView(
            execution_mode="PAPER",
            automation_enabled=self._settings.AUTOMATION_ENABLED,
            ai_research_enabled=self._settings.AUTOMATION_AI_RESEARCH_ENABLED,
            auto_execute_approved=self._settings.AUTOMATION_AUTO_EXECUTE_APPROVED,
            timezone="Asia/Kolkata",
            control=control,
            redis=redis_health,
            nse_session={
                "as_of_utc": session_info.as_of_utc.isoformat(),
                "as_of_ist": to_ist(session_info.as_of_utc).isoformat(),
                "session_date": session_info.session_date.isoformat(),
                "is_trading_day": session_info.is_trading_day,
                "is_market_open": session_info.is_market_open,
                "is_pre_open": session_info.is_pre_open,
                "holiday_name": session_info.holiday_name,
                "last_trading_day": session_info.last_trading_day.isoformat(),
                "next_trading_day": session_info.next_trading_day.isoformat(),
            },
            workers=workers,
            active_alert_count=unack,
            recent_jobs=recent_jobs,
        )
