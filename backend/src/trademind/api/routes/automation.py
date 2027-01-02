"""Phase 8 automation control, monitoring, heartbeat, alert, and daily report API routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from trademind.api.deps import get_automation_service
from trademind.automation.models import (
    AlertSeverity,
    AutomationJobStatus,
    AutomationJobType,
    AutomationJobView,
    AutomationStateView,
    AutomationStatusView,
    ControlActionRequest,
    DailyReportRequest,
    DailyReportView,
    ManualRunRequest,
    MonitoringAlertView,
    ResumeRequest,
    WorkerHeartbeatView,
)
from trademind.automation.service import AutomationService

automation_router = APIRouter(prefix="/automation", tags=["automation"])

AutomationServiceDep = Annotated[AutomationService, Depends(get_automation_service)]


@automation_router.get(
    "/status",
    response_model=AutomationStatusView,
    summary="Unified operational status of automated PAPER engine, Redis, workers & NSE session",
)
def automation_status(service: AutomationServiceDep) -> AutomationStatusView:
    return service.get_status()


@automation_router.post(
    "/pause",
    response_model=AutomationStateView,
    summary="Pause automated market-data and strategy scheduling",
)
def pause_automation(
    payload: ControlActionRequest,
    service: AutomationServiceDep,
) -> AutomationStateView:
    return service.pause(reason=payload.reason, updated_by=payload.updated_by)


@automation_router.post(
    "/resume",
    response_model=AutomationStateView,
    summary="Resume automated scheduling (requires reset_kill_switch=true if killed)",
)
def resume_automation(
    payload: ResumeRequest,
    service: AutomationServiceDep,
) -> AutomationStateView:
    return service.resume(
        reason=payload.reason,
        updated_by=payload.updated_by,
        reset_kill_switch=payload.reset_kill_switch,
    )


@automation_router.post(
    "/kill-switch",
    response_model=AutomationStateView,
    summary="Emergency kill switch: cancels active PAPER orders and halts automation",
)
def trigger_kill_switch(
    payload: ControlActionRequest,
    service: AutomationServiceDep,
) -> AutomationStateView:
    return service.trigger_kill_switch(reason=payload.reason, updated_by=payload.updated_by)


@automation_router.get(
    "/jobs",
    response_model=list[AutomationJobView],
    summary="List recent idempotent automation jobs",
)
def list_jobs(
    service: AutomationServiceDep,
    job_type: Annotated[AutomationJobType | None, Query()] = None,
    status: Annotated[AutomationJobStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AutomationJobView]:
    return service.list_jobs(job_type=job_type, status=status, limit=limit)


@automation_router.get(
    "/heartbeats",
    response_model=list[WorkerHeartbeatView],
    summary="List worker, Beat scheduler, and API heartbeats",
)
def list_heartbeats(service: AutomationServiceDep) -> list[WorkerHeartbeatView]:
    return service.list_heartbeats()


@automation_router.get(
    "/alerts",
    response_model=list[MonitoringAlertView],
    summary="List monitoring alerts for orders, positions, quotes, and worker health",
)
def list_alerts(
    service: AutomationServiceDep,
    severity: Annotated[AlertSeverity | None, Query()] = None,
    acknowledged: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MonitoringAlertView]:
    return service.list_alerts(severity=severity, acknowledged=acknowledged, limit=limit)


@automation_router.post(
    "/alerts/{alert_id}/acknowledge",
    response_model=MonitoringAlertView,
    summary="Acknowledge a monitoring alert",
)
def acknowledge_alert(
    alert_id: UUID,
    service: AutomationServiceDep,
) -> MonitoringAlertView:
    return service.acknowledge_alert(alert_id)


@automation_router.get(
    "/reports/daily",
    response_model=list[DailyReportView],
    summary="List daily operational & PAPER portfolio reports (Asia/Kolkata)",
)
def list_daily_reports(
    service: AutomationServiceDep,
    limit: Annotated[int, Query(ge=1, le=365)] = 30,
) -> list[DailyReportView]:
    return service.list_daily_reports(limit=limit)


@automation_router.get(
    "/reports/daily/{report_date}",
    response_model=DailyReportView,
    summary="Fetch a specific IST daily report (YYYY-MM-DD)",
)
def get_daily_report(
    report_date: str,
    service: AutomationServiceDep,
) -> DailyReportView:
    return service.get_daily_report(report_date)


@automation_router.post(
    "/reports/daily/generate",
    response_model=DailyReportView,
    summary="Generate or refresh an IST daily report",
)
def generate_daily_report(
    payload: DailyReportRequest,
    service: AutomationServiceDep,
) -> DailyReportView:
    return service.generate_daily_report(
        report_date=payload.report_date,
        force=payload.force,
        worker_name="api",
    )


@automation_router.post(
    "/run/market-data",
    response_model=AutomationJobView,
    summary="Run an idempotent market-data refresh cycle now",
)
def run_market_data_now(
    payload: ManualRunRequest,
    service: AutomationServiceDep,
) -> AutomationJobView:
    return service.run_market_data_sync(force=payload.force, worker_name="api")


@automation_router.post(
    "/run/cycle",
    response_model=AutomationJobView,
    summary="Run an idempotent strategy / optional AI / approved PAPER order cycle now",
)
def run_strategy_cycle_now(
    payload: ManualRunRequest,
    service: AutomationServiceDep,
) -> AutomationJobView:
    return service.run_strategy_cycle(force=payload.force, worker_name="api")


@automation_router.post(
    "/run/monitor",
    response_model=AutomationJobView,
    summary="Run independent pending-order and open-position monitoring now",
)
def run_monitor_now(
    payload: ManualRunRequest,
    service: AutomationServiceDep,
) -> AutomationJobView:
    return service.run_order_monitor(force=payload.force, worker_name="api")


@automation_router.post(
    "/run/recover",
    summary="Recover orphaned RUNNING jobs and mark expired worker heartbeats offline",
)
def run_recovery_now(service: AutomationServiceDep) -> dict[str, object]:
    return service.recover_stale_jobs()
