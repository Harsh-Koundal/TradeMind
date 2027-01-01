"""Integration tests for Phase 1 market-data DB schema, migrations, and REST API."""

from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings, make_alembic_config
from trademind.core.config import Settings
from trademind.db.models import InstrumentRecord, OHLCVCandleRecord
from trademind.domain.enums import MarketDataProviderName


def test_phase1_alembic_migration_upgrade_downgrade_roundtrip(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'phase1_roundtrip.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine.begin() as conn:
            cfg = make_alembic_config(db_url, connection=conn)
            command.upgrade(cfg, "head")
            tables = set(inspect(conn).get_table_names())
            assert {
                "instrument_provider_mappings",
                "ohlcv_candles",
                "market_quotes",
                "market_data_sync_runs",
            }.issubset(tables)

            command.downgrade(cfg, "20270101_0001")
            tables_after = set(inspect(conn).get_table_names())
            assert "paper_accounts" in tables_after
            assert "ohlcv_candles" not in tables_after

            command.upgrade(cfg, "head")
            assert "ohlcv_candles" in set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


def test_ohlcv_db_check_constraints_reject_invalid_rows(
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    from datetime import UTC, datetime

    engine, _ = migrated_sqlite_engine
    with Session(engine) as session:
        inst = InstrumentRecord(
            id=uuid4(),
            symbol="TEST",
            exchange="NSE",
            name="Test Co",
            asset_class="EQUITY",
            currency="INR",
        )
        session.add(inst)
        session.flush()

        bad_candle = OHLCVCandleRecord(
            id=uuid4(),
            instrument_id=inst.id,
            interval="ONE_DAY",
            open_time=datetime(2027, 1, 1, 0, 0, tzinfo=UTC),
            close_time=datetime(2027, 1, 1, 6, 15, tzinfo=UTC),
            open=Decimal("100.0000"),
            high=Decimal("90.0000"),  # invalid: high < low
            low=Decimal("95.0000"),
            close=Decimal("98.0000"),
            volume=100,
            provider="fixture",
        )
        session.add(bad_candle)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_market_data_end_to_end_api_flow_with_deduplication(api_client: TestClient) -> None:
    # 1. Status & calendar endpoints
    status_resp = api_client.get("/api/v1/market-data/status")
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["provider"]["name"] == "fixture"
    assert status_body["provider"]["read_only"] is True
    assert status_body["counts"]["instruments"] == 0

    cal_resp = api_client.get("/api/v1/market-data/calendar?at=2027-01-26T06:00:00Z")
    assert cal_resp.status_code == 200
    assert cal_resp.json()["session"]["is_trading_day"] is False
    assert cal_resp.json()["session"]["holiday_name"] == "Republic Day"

    # 2. Instrument discovery & symbol/token mapping
    sync_inst = api_client.post("/api/v1/market-data/instruments/sync", json={"exchange": "NSE"})
    assert sync_inst.status_code == 200
    assert sync_inst.json()["inserted_count"] >= 5

    # Re-sync is idempotent
    sync_inst_again = api_client.post(
        "/api/v1/market-data/instruments/sync",
        json={"exchange": "NSE"},
    )
    assert sync_inst_again.status_code == 200
    assert sync_inst_again.json()["inserted_count"] == 0

    inst_list = api_client.get("/api/v1/market-data/instruments?q=RELIANCE&limit=10")
    assert inst_list.status_code == 200
    assert inst_list.json()["total"] == 1
    assert inst_list.json()["items"][0]["active_mapping"]["provider_token"] == "2885"

    mapping = api_client.get("/api/v1/market-data/instruments/RELIANCE/mapping")
    assert mapping.status_code == 200
    assert mapping.json()["mappings"][0]["trading_symbol"] == "RELIANCE-EQ"

    # 3. Historical OHLCV sync + deduplication
    candle_req = {
        "symbol": "RELIANCE",
        "exchange": "NSE",
        "interval": "ONE_DAY",
        "start": "2026-12-20T00:00:00Z",
        "end": "2027-01-01T18:00:00Z",
    }
    first_sync = api_client.post("/api/v1/market-data/candles/sync", json=candle_req)
    assert first_sync.status_code == 200
    inserted = first_sync.json()["inserted_count"]
    assert inserted > 0

    second_sync = api_client.post("/api/v1/market-data/candles/sync", json=candle_req)
    assert second_sync.status_code == 200
    assert second_sync.json()["inserted_count"] == 0
    assert second_sync.json()["duplicate_count"] == inserted

    candles_resp = api_client.get(
        "/api/v1/market-data/candles?symbol=RELIANCE&interval=ONE_DAY&limit=50"
    )
    assert candles_resp.status_code == 200
    candles_body = candles_resp.json()
    assert candles_body["count"] == inserted
    # Prices serialized as strings preserving Decimal precision
    assert isinstance(candles_body["candles"][0]["open"], str)
    assert "." in candles_body["candles"][0]["open"]

    # 4. Quote refresh, retrieval, freshness report & sync audit log
    quote_refresh = api_client.post(
        "/api/v1/market-data/quotes/refresh",
        json={"symbols": ["RELIANCE", "TCS"], "exchange": "NSE"},
    )
    assert quote_refresh.status_code == 200
    assert quote_refresh.json()["stored_count"] == 2
    assert isinstance(quote_refresh.json()["quotes"][0]["ltp"], str)

    quotes_resp = api_client.get("/api/v1/market-data/quotes?symbols=RELIANCE,TCS")
    assert quotes_resp.status_code == 200
    assert len(quotes_resp.json()) == 2

    freshness = api_client.get("/api/v1/market-data/freshness?interval=ONE_DAY")
    assert freshness.status_code == 200
    assert any(item["symbol"] == "RELIANCE" for item in freshness.json())

    runs = api_client.get("/api/v1/market-data/sync-runs?limit=10")
    assert runs.status_code == 200
    assert len(runs.json()) >= 4


def test_angel_one_provider_requires_credentials() -> None:
    with pytest.raises(ValidationError, match="ANGELONE_API_KEY"):
        Settings(
            _env_file=None,
            DATABASE_URL="postgresql+psycopg://u:p@127.0.0.1:5432/trademind",
            MARKET_DATA_PROVIDER=MarketDataProviderName.ANGEL_ONE,
        )


def test_invalid_symbol_mapping_returns_404(api_client: TestClient) -> None:
    resp = api_client.get("/api/v1/market-data/instruments/NONEXISTENT/mapping")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_fixture_settings_helper_smoke() -> None:
    settings = build_test_settings("sqlite+pysqlite:///:memory:")
    assert settings.MARKET_DATA_PROVIDER == MarketDataProviderName.FIXTURE
