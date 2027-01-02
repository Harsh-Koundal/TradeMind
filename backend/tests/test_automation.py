"""Comprehensive tests for Phase 8 automation, scheduling, recovery, Redis, Celery & API."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import build_test_settings, make_alembic_config
from trademind.ai.gateway import Gateway
from trademind.ai.providers import MockProvider
from trademind.automation.celery_app import create_celery_app
from trademind.automation.locks import ping_redis, redis_job_lock, write_redis_heartbeat
from trademind.automation.models import (
    AlertCategory,
    AutomationJobStatus,
    AutomationJobType,
    AutomationRunState,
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
)
from trademind.automation.service import AutomationService
from trademind.core.config import Settings
from trademind.core.errors import ConflictError
from trademind.db.models import (
    AutomationJobRecord,
    AutomationStateRecord,
    InstrumentRecord,
    MarketQuoteRecord,
    OHLCVCandleRecord,
    WorkerHeartbeatRecord,
)
from trademind.domain.enums import OrderSide, OrderType
from trademind.domain.orders import OrderRequest
from trademind.main import create_app
from trademind.market_data.calendar import IST, NSEMarketCalendar
from trademind.market_data.fixtures import FixtureMarketDataProvider
from trademind.services.market_data import MarketDataService
from trademind.services.orders import OrderManagementSystem
from trademind.services.research import ResearchService


def _build_service(
    engine: Engine,
    db_url: str,
    **setting_overrides: object,
) -> tuple[AutomationService, Settings]:
    overrides: dict[str, object] = {
        "PORTFOLIO_STARTING_CAPITAL": Decimal("100000"),
        "PAPER_MAX_EXPOSURE_INR": Decimal("100000"),
        "PAPER_MAX_SYMBOL_INR": Decimal("50000"),
        "PAPER_MAX_LOSS_INR": Decimal("5000"),
        "AUTOMATION_SYMBOLS": ["RELIANCE", "NIFTYBEES"],
        "AUTOMATION_ENABLED": True,
        "AUTOMATION_CANDLE_LOOKBACK_DAYS": 90,
        "AUTOMATION_PENDING_ORDER_MAX_AGE_MINUTES": 15,
    }
    overrides.update(setting_overrides)
    settings = build_test_settings(db_url, **overrides)
    calendar = NSEMarketCalendar()
    provider = FixtureMarketDataProvider(calendar=calendar)
    md_service = MarketDataService(provider=provider, calendar=calendar, settings=settings)
    research = ResearchService()
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    service = AutomationService(
        session_factory=factory,
        settings=settings,
        calendar=calendar,
        market_data_service=md_service,
        research_service=research,
        ai_gateway=Gateway(MockProvider()),
        redis_client=None,
    )
    return service, settings


def _seed_uptrend(engine: Engine, symbol: str, now_utc: datetime) -> InstrumentRecord:
    base = now_utc - timedelta(days=50)
    price = Decimal("100.00")
    with Session(engine) as db:
        inst = db.query(InstrumentRecord).filter_by(symbol=symbol, exchange="NSE").first()
        if inst is None:
            inst = InstrumentRecord(
                id=uuid4(),
                symbol=symbol,
                exchange="NSE",
                name=f"{symbol} Test",
                asset_class="EQUITY",
                currency="INR",
            )
            db.add(inst)
            db.flush()
        for i in range(50):
            price += Decimal("1.00") if i % 4 != 3 else Decimal("-0.80")
            open_t = base + timedelta(days=i)
            db.add(
                OHLCVCandleRecord(
                    id=uuid4(),
                    instrument_id=inst.id,
                    interval="ONE_DAY",
                    open_time=open_t,
                    close_time=open_t + timedelta(hours=6, minutes=15),
                    open=price,
                    high=price + Decimal("1.5000"),
                    low=max(Decimal("0.5000"), price - Decimal("1.5000")),
                    close=price,
                    volume=150_000,
                    provider="fixture",
                )
            )
        db.commit()
        db.refresh(inst)
        return inst


def test_phase8_migration_roundtrip_and_constraints(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'phase8_roundtrip.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine.begin() as conn:
            cfg = make_alembic_config(db_url, connection=conn)
            command.upgrade(cfg, "head")
            tables = set(inspect(conn).get_table_names())
            assert {
                "automation_state",
                "automation_jobs",
                "worker_heartbeats",
                "daily_reports",
                "monitoring_alerts",
            }.issubset(tables)

            command.downgrade(cfg, "20270101_0007")
            assert "automation_jobs" not in set(inspect(conn).get_table_names())
            assert "ai_usage" in set(inspect(conn).get_table_names())

            command.upgrade(cfg, "head")
            assert "automation_jobs" in set(inspect(conn).get_table_names())

        with Session(engine) as db:
            db.add(AutomationStateRecord(id=1, state="INVALID", execution_mode="PAPER"))
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()

            db.add(
                AutomationJobRecord(
                    id=uuid4(),
                    idempotency_key="live-attempt",
                    job_type="STRATEGY_CYCLE",
                    status="RUNNING",
                    execution_mode="LIVE",
                )
            )
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()
    finally:
        engine.dispose()


def test_config_validates_redis_and_symbols() -> None:
    settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://u:p@127.0.0.1:5432/trademind",
        REDIS_URL="redis://127.0.0.1:6379/1",
        AUTOMATION_SYMBOLS="reliance, tcs , INFY, TCS",
    )
    assert settings.AUTOMATION_SYMBOLS == ["RELIANCE", "TCS", "INFY"]
    assert settings.celery_broker_url_value == "redis://127.0.0.1:6379/1"

    with pytest.raises(ValidationError, match="redis://"):
        Settings(
            _env_file=None,
            DATABASE_URL="postgresql+psycopg://u:p@127.0.0.1:5432/trademind",
            REDIS_URL="http://127.0.0.1:6379/0",
        )


def test_market_aware_scheduler_uses_nse_calendar_and_ist() -> None:
    cal = NSEMarketCalendar()
    trading_open = datetime(2027, 1, 1, 11, 30, tzinfo=IST).astimezone(UTC)
    pre_open = datetime(2027, 1, 1, 9, 5, tzinfo=IST).astimezone(UTC)
    after_report = datetime(2027, 1, 1, 15, 50, tzinfo=IST).astimezone(UTC)
    holiday = datetime(2027, 1, 26, 11, 30, tzinfo=IST).astimezone(UTC)  # Republic Day
    weekend = datetime(2027, 1, 2, 11, 30, tzinfo=IST).astimezone(UTC)  # Saturday

    assert is_strategy_window(cal, trading_open) is True
    assert is_market_data_window(cal, trading_open) is True
    assert is_market_data_window(cal, pre_open) is True
    assert is_strategy_window(cal, pre_open) is False
    assert is_pre_open_window(cal, pre_open, hour_ist=9, minute_ist=0) is True
    assert is_daily_report_due(cal, after_report, hour_ist=15, minute_ist=45) is True
    assert is_daily_report_due(cal, trading_open, hour_ist=15, minute_ist=45) is False

    assert is_strategy_window(cal, holiday) is False
    assert is_market_data_window(cal, holiday) is False
    assert is_daily_report_due(cal, holiday, hour_ist=15, minute_ist=45) is False
    assert is_strategy_window(cal, weekend) is False

    b1 = current_time_bucket(trading_open, 300)
    b2 = current_time_bucket(trading_open + timedelta(seconds=120), 300)
    assert b1 == b2
    assert build_idempotency_key(AutomationJobType.DAILY_REPORT, after_report) == (
        "DAILY_REPORT:2027-01-01"
    )


def test_redis_helpers_handle_locks_heartbeats_and_outage() -> None:
    fake = MagicMock()
    fake.ping.return_value = True
    fake.set.return_value = True
    assert ping_redis(fake).connected is True
    assert write_redis_heartbeat(fake, worker_name="w1", role="worker") is True

    with redis_job_lock(fake, "cycle", ttl_seconds=60) as acquired:
        assert acquired is True
    fake.eval.assert_called_once()

    # Contention returns acquired=False
    fake.set.return_value = False
    with redis_job_lock(fake, "cycle", ttl_seconds=60) as acquired:
        assert acquired is False

    # Redis outage degrades gracefully without crashing
    broken = MagicMock()
    broken.ping.side_effect = RedisError("connection refused")
    broken.set.side_effect = RedisError("connection refused")
    assert ping_redis(broken).connected is False
    with redis_job_lock(broken, "cycle", ttl_seconds=60) as acquired:
        assert acquired is True


def test_celery_app_configures_ist_beat_and_durability() -> None:
    settings = build_test_settings("sqlite+pysqlite:///:memory:")
    app = create_celery_app(settings)
    assert app.conf.timezone == "Asia/Kolkata"
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    schedule_keys = set(app.conf.beat_schedule.keys())
    assert {
        "trademind-pre-open-sync",
        "trademind-market-data-refresh",
        "trademind-strategy-cycle",
        "trademind-order-position-monitor",
        "trademind-daily-report",
        "trademind-restart-recovery",
        "trademind-heartbeat",
    }.issubset(schedule_keys)


def test_idempotent_jobs_retries_and_restart_recovery(
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    engine, db_url = migrated_sqlite_engine
    service, _ = _build_service(engine, db_url)
    now = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)

    # First claim executes; second claim skips; FAILED allows retry with attempts=2
    job_id, should_run = service.claim_job(
        idempotency_key="job-key-1",
        job_type=AutomationJobType.STRATEGY_CYCLE,
        scheduled_for=now,
        worker_name="w1",
    )
    assert should_run is True

    _, should_run_dup = service.claim_job(
        idempotency_key="job-key-1",
        job_type=AutomationJobType.STRATEGY_CYCLE,
        scheduled_for=now,
        worker_name="w2",
    )
    assert should_run_dup is False

    service.finish_job(job_id, status=AutomationJobStatus.FAILED, error_message="transient error")
    retry_id, should_retry = service.claim_job(
        idempotency_key="job-key-1",
        job_type=AutomationJobType.STRATEGY_CYCLE,
        scheduled_for=now,
        worker_name="w2",
    )
    assert should_retry is True
    assert retry_id == job_id
    assert service.get_job(job_id).attempts == 2
    service.finish_job(job_id, status=AutomationJobStatus.SUCCEEDED, summary={"ok": True})

    # Stale RUNNING job & expired heartbeat recovered
    old_time = now - timedelta(minutes=30)
    with Session(engine) as db:
        db.add(
            AutomationJobRecord(
                id=uuid4(),
                idempotency_key="stale-job-1",
                job_type="MARKET_DATA_SYNC",
                status="RUNNING",
                execution_mode="PAPER",
                attempts=1,
                scheduled_for=old_time,
                started_at=old_time,
                summary={},
            )
        )
        db.add(
            WorkerHeartbeatRecord(
                worker_name="dead-worker",
                role="worker",
                hostname="host1",
                pid=99,
                status="ONLINE",
                execution_mode="PAPER",
                last_heartbeat_at=old_time,
                metadata_json={},
            )
        )
        db.commit()

    recovery = service.recover_stale_jobs(stale_after_minutes=10, now_utc=now)
    assert recovery["recovered_jobs_count"] == 1
    assert recovery["offline_workers_count"] == 1
    alerts = service.list_alerts()
    categories = {a.category for a in alerts}
    assert AlertCategory.RECOVERY in categories
    assert AlertCategory.WORKER_HEALTH in categories

    hb = service.record_heartbeat(role=WorkerRole.BEAT, worker_name="beat-1", now_utc=now)
    assert hb.status == WorkerStatus.ONLINE


def test_pause_resume_and_kill_switch_cancel_pending_orders(
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    engine, db_url = migrated_sqlite_engine
    service, settings = _build_service(engine, db_url)
    now = datetime(2027, 1, 1, 11, 30, tzinfo=IST).astimezone(UTC)

    # Sync market data so RELIANCE has a mapping & fresh quote
    md_job = service.run_market_data_sync(force=True, now_utc=now)
    assert md_job.status == AutomationJobStatus.SUCCEEDED

    with Session(engine) as db:
        inst = db.query(InstrumentRecord).filter_by(symbol="RELIANCE", exchange="NSE").one()
        inst_id = inst.id
        # Ensure quote timestamp matches current wall-clock for OMS freshness check
        db.add(
            MarketQuoteRecord(
                id=uuid4(),
                instrument_id=inst_id,
                provider="fixture",
                ltp=Decimal("2450.0000"),
                fetched_at=datetime.now(UTC),
                source_timestamp=datetime.now(UTC),
                is_stale=False,
                freshness_reason="test fresh",
            )
        )
        db.commit()

    with Session(engine) as db:
        order = OrderManagementSystem(db, settings).submit(
            OrderRequest(
                client_order_id="pending-before-kill",
                instrument_id=inst_id,
                side=OrderSide.BUY,
                order_type=OrderType.LIMIT,
                quantity=Decimal("1"),
                limit_price=Decimal("2400.00"),
            )
        )
    assert order.status == "PENDING"

    # Pause halts strategy cycles
    paused = service.pause(reason="Maintenance", updated_by="tester")
    assert paused.state == AutomationRunState.PAUSED
    skipped = service.run_strategy_cycle(force=True, now_utc=now)
    assert skipped.status == AutomationJobStatus.SKIPPED

    resumed = service.resume(reason="Done", updated_by="tester")
    assert resumed.state == AutomationRunState.RUNNING

    # Kill switch cancels active pending order and blocks plain resume
    killed = service.trigger_kill_switch(reason="Risk stop", updated_by="tester")
    assert killed.state == AutomationRunState.KILLED
    assert killed.kill_switch_enabled is True

    with Session(engine) as db:
        detail = OrderManagementSystem(db, settings).detail(order.id)
    assert detail.status == "CANCELLED"
    assert detail.closed_reason == "KILL_SWITCH"

    with pytest.raises(ConflictError, match="kill switch"):
        service.resume(reason="Oops", updated_by="tester", reset_kill_switch=False)

    reset = service.resume(reason="Cleared", updated_by="tester", reset_kill_switch=True)
    assert reset.state == AutomationRunState.RUNNING
    assert reset.kill_switch_enabled is False


def test_cycle_with_ai_and_approved_paper_order_plus_monitor_and_report(
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    engine, db_url = migrated_sqlite_engine
    service, _ = _build_service(
        engine,
        db_url,
        AUTOMATION_AI_RESEARCH_ENABLED=True,
        AUTOMATION_AUTO_EXECUTE_APPROVED=True,
        AUTOMATION_SYMBOLS=["RELIANCE"],
    )
    market_open = datetime(2027, 1, 1, 11, 30, tzinfo=IST).astimezone(UTC)

    # Holiday schedule skips cleanly
    holiday_job = service.run_strategy_cycle(
        force=False,
        now_utc=datetime(2027, 1, 26, 11, 30, tzinfo=IST).astimezone(UTC),
    )
    assert holiday_job.status == AutomationJobStatus.SKIPPED

    # Seed uptrend history + instruments + quote
    service.run_market_data_sync(force=True, pre_open=True, now_utc=market_open)
    _seed_uptrend(engine, "RELIANCE", market_open)

    cycle_job = service.run_strategy_cycle(force=True, now_utc=market_open)
    assert cycle_job.status == AutomationJobStatus.SUCCEEDED
    assert cycle_job.summary["signals_evaluated"] == 1
    assert cycle_job.summary["ai_research_enabled"] is True

    # Independent monitor runs cleanly
    mon_job = service.run_order_monitor(force=True, now_utc=market_open)
    assert mon_job.status == AutomationJobStatus.SUCCEEDED
    assert "equity" in mon_job.summary

    # Daily report refuses before EOD without force=True
    with pytest.raises(ConflictError):
        service.generate_daily_report(now_utc=market_open, force=False)

    eod = datetime(2027, 1, 1, 16, 0, tzinfo=IST).astimezone(UTC)
    report = service.generate_daily_report(now_utc=eod, force=False)
    assert report.report_date == "2027-01-01"
    assert report.timezone == "Asia/Kolkata"
    assert report.execution_mode == "PAPER"

    # Re-running returns persisted report idempotently
    report_again = service.generate_daily_report(now_utc=eod, force=False)
    assert report_again.generated_at == report.generated_at


def test_automation_api_endpoints(migrated_sqlite_engine: tuple[Engine, str]) -> None:
    engine, db_url = migrated_sqlite_engine
    settings = build_test_settings(db_url, AUTOMATION_ENABLED=True)
    app = create_app(settings, engine=engine)
    with TestClient(app) as client:
        status_resp = client.get("/api/v1/automation/status")
        assert status_resp.status_code == 200
        body = status_resp.json()
        assert body["execution_mode"] == "PAPER"
        assert body["timezone"] == "Asia/Kolkata"
        assert body["control"]["state"] == "RUNNING"

        assert client.post("/api/v1/automation/pause", json={"reason": "test"}).status_code == 200
        assert (
            client.post("/api/v1/automation/resume", json={"reason": "test"}).status_code == 200
        )
        assert (
            client.post("/api/v1/automation/kill-switch", json={"reason": "test"}).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/automation/resume",
                json={"reason": "test", "reset_kill_switch": False},
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/v1/automation/resume",
                json={"reason": "test", "reset_kill_switch": True},
            ).status_code
            == 200
        )

        # Acknowledge kill-switch alert
        alerts = client.get("/api/v1/automation/alerts?acknowledged=false").json()
        assert len(alerts) >= 1
        ack = client.post(f"/api/v1/automation/alerts/{alerts[0]['id']}/acknowledge")
        assert ack.status_code == 200
        assert ack.json()["acknowledged"] is True

        # Trigger daily report & fetch it
        gen = client.post(
            "/api/v1/automation/reports/daily/generate",
            json={"report_date": "2027-01-01", "force": True},
        )
        assert gen.status_code == 200
        assert client.get("/api/v1/automation/reports/daily/2027-01-01").status_code == 200
        assert len(client.get("/api/v1/automation/reports/daily").json()) == 1

        # Recovery & monitor endpoints
        assert client.post("/api/v1/automation/run/recover").status_code == 200
        assert (
            client.post("/api/v1/automation/run/monitor", json={"force": True}).status_code == 200
        )
        assert client.get("/api/v1/automation/jobs").status_code == 200
        assert client.get("/api/v1/automation/heartbeats").status_code == 200
