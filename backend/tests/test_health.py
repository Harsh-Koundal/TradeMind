"""Tests for /health, /ready, and /api/v1/system/info endpoints."""

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from tests.conftest import build_test_settings
from trademind.main import create_app


def test_health_endpoint_returns_ok(api_client: TestClient) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["execution_mode"] == "PAPER"
    assert body["environment"] == "test"
    assert "timestamp" in body


def test_readiness_endpoint_ready_when_migrated(api_client: TestClient) -> None:
    resp = api_client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["execution_mode"] == "PAPER"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["migrations"]["status"] == "ok"


def test_readiness_endpoint_503_when_migrations_pending(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'unmigrated.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        app = create_app(build_test_settings(db_url), engine=engine)
        with TestClient(app) as client:
            resp = client.get("/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "not_ready"
        assert body["checks"]["database"]["status"] == "ok"
        assert body["checks"]["migrations"]["status"] == "pending"
    finally:
        engine.dispose()


def test_readiness_endpoint_503_when_database_unavailable(tmp_path: Path) -> None:
    # Point to a directory path so SQLite connection deterministically fails.
    bad_url = f"sqlite+pysqlite:///{tmp_path}"
    engine = create_engine(bad_url, connect_args={"check_same_thread": False})
    try:
        app = create_app(build_test_settings(bad_url), engine=engine)
        with TestClient(app) as client:
            resp = client.get("/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "not_ready"
        assert body["checks"]["database"]["status"] == "unavailable"
        assert body["checks"]["migrations"]["status"] == "unavailable"
    finally:
        engine.dispose()


def test_system_info_reports_phase_and_capabilities(api_client: TestClient) -> None:
    resp = api_client.get("/api/v1/system/info")
    assert resp.status_code == 200
    body = resp.json()
    assert body["execution_mode"] == "PAPER"
    assert body["supported_execution_modes"] == ["PAPER"]
    assert body["localhost_only"] is True
    assert body["phase"] == "Phase 11 — Personal Paper Handoff"
    caps = body["capabilities"]
    assert caps["paper_mode_only"] is True
    assert caps["market_data"] is True
    assert caps["strategies"] is True
    assert caps["ai_research"] is True
    assert caps["automation"] is True
    assert caps["broker_execution"] is False
    assert caps["live_trading"] is False
