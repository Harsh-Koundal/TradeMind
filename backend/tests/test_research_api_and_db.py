"""Integration tests for Phase 2 DB migration, constraints & research REST API."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import make_alembic_config
from trademind.db.models import (
    InstrumentRecord,
    OHLCVCandleRecord,
    SignalCandidateRecord,
)


def _seed_candles(
    session: Session,
    *,
    symbol: str,
    closes: list[Decimal],
    start: datetime,
) -> InstrumentRecord:
    inst = InstrumentRecord(
        id=uuid4(),
        symbol=symbol,
        exchange="NSE",
        name=f"{symbol} Test Equity",
        asset_class="EQUITY",
        currency="INR",
    )
    session.add(inst)
    session.flush()
    for i, c in enumerate(closes):
        open_t = start + timedelta(days=i)
        session.add(
            OHLCVCandleRecord(
                id=uuid4(),
                instrument_id=inst.id,
                interval="ONE_DAY",
                open_time=open_t,
                close_time=open_t + timedelta(hours=6, minutes=15),
                open=c,
                high=c + Decimal("1.5000"),
                low=max(Decimal("0.5000"), c - Decimal("1.5000")),
                close=c,
                volume=150_000,
                provider="fixture",
            )
        )
    session.commit()
    return inst


def test_phase2_alembic_migration_roundtrip(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'phase2_roundtrip.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine.begin() as conn:
            cfg = make_alembic_config(db_url, connection=conn)
            command.upgrade(cfg, "head")
            assert "signal_candidates" in set(inspect(conn).get_table_names())

            command.downgrade(cfg, "20270101_0002")
            assert "signal_candidates" not in set(inspect(conn).get_table_names())
            assert "ohlcv_candles" in set(inspect(conn).get_table_names())

            command.upgrade(cfg, "head")
            assert "signal_candidates" in set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


def test_signal_candidates_db_constraints(migrated_sqlite_engine: tuple[Engine, str]) -> None:
    engine, _ = migrated_sqlite_engine
    with Session(engine) as session:
        inst = InstrumentRecord(
            id=uuid4(),
            symbol="CONSTR",
            exchange="NSE",
            name="Constraint Check Co",
            asset_class="EQUITY",
            currency="INR",
        )
        session.add(inst)
        session.flush()

        bad = SignalCandidateRecord(
            id=uuid4(),
            instrument_id=inst.id,
            interval="ONE_DAY",
            strategy_id="trend_following_ema_macd",
            strategy_version="1.0.0",
            config_hash="abc123",
            is_experimental=True,
            action="SHORT",  # invalid
            status="ACTIVE",
            confidence=Decimal("0.5000"),
            summary="bad",
            as_of_time=datetime(2027, 1, 1, tzinfo=UTC),
        )
        session.add(bad)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_research_api_end_to_end_flow(
    api_client: TestClient,
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_sqlite_engine
    start = datetime(2026, 10, 1, 3, 45, tzinfo=UTC)
    up_closes = []
    price = Decimal("100.00")
    for i in range(50):
        price += Decimal("1.00") if i % 4 != 3 else Decimal("-0.80")
        up_closes.append(price)

    with Session(engine) as session:
        _seed_candles(session, symbol="TRENDCO", closes=up_closes, start=start)
        _seed_candles(session, symbol="SHORTCO", closes=up_closes[:8], start=start)
        _seed_candles(
            session,
            symbol="NIFTYBEES",
            closes=[Decimal("200") + Decimal(i) * Decimal("0.10") for i in range(50)],
            start=start,
        )

    as_of_dt = start + timedelta(days=49, hours=8)
    as_of_iso = as_of_dt.isoformat()

    # 1. List registered strategies
    strats = api_client.get("/api/v1/research/strategies")
    assert strats.status_code == 200
    ids = {s["strategy_id"] for s in strats.json()}
    assert ids == {"trend_following_ema_macd", "momentum_roc_rsi_volume"}

    # 2. Compute deterministic indicator snapshot
    ind_resp = api_client.post(
        "/api/v1/research/indicators",
        json={
            "symbol": "TRENDCO",
            "exchange": "NSE",
            "interval": "ONE_DAY",
            "as_of": as_of_iso,
        },
    )
    assert ind_resp.status_code == 200
    ind = ind_resp.json()
    assert ind["completed_candle_count"] == 50
    assert ind["relative_strength"] is not None
    assert ind["rsi"] is not None
    assert ind["macd"] is not None
    assert ind["atr"] is not None
    assert ind["volatility_annualized"] is not None

    # 3. Evaluate & persist signal candidate
    eval_resp = api_client.post(
        "/api/v1/research/signals/evaluate",
        json={
            "strategy_id": "trend_following_ema_macd",
            "symbol": "TRENDCO",
            "exchange": "NSE",
            "interval": "ONE_DAY",
            "as_of": as_of_iso,
            "persist": True,
        },
    )
    assert eval_resp.status_code == 200
    cand = eval_resp.json()
    assert cand["action"] == "BUY"
    assert cand["status"] == "ACTIVE"
    assert cand["order_execution_enabled"] is False
    assert cand["id"] is not None

    # 4. List signals — active at as_of, expired 3 days later
    list_active = api_client.get(
        f"/api/v1/research/signals?include_expired=false&as_of={as_of_iso}"
    )
    assert list_active.status_code == 200
    assert len(list_active.json()) == 1

    future_check = (as_of_dt + timedelta(days=5)).isoformat()
    list_no_expired = api_client.get(
        f"/api/v1/research/signals?include_expired=false&as_of={future_check}"
    )
    assert list_no_expired.status_code == 200
    assert len(list_no_expired.json()) == 0

    # 5. Stock screener — matches TRENDCO, skips SHORTCO cleanly
    screen_resp = api_client.post(
        "/api/v1/research/screen",
        json={
            "exchange": "NSE",
            "interval": "ONE_DAY",
            "as_of": as_of_iso,
            "strategy_id": "trend_following_ema_macd",
            "criteria": {
                "min_completed_candles": 35,
                "require_above_ema_slow": True,
                "allowed_actions": ["BUY"],
            },
        },
    )
    assert screen_resp.status_code == 200
    body = screen_resp.json()
    assert any(m["symbol"] == "TRENDCO" for m in body["matches"])
    assert any(s["symbol"] == "SHORTCO" for s in body["skipped"])

    # 6. Unknown strategy -> 404; invalid params -> 422
    bad_strat = api_client.post(
        "/api/v1/research/signals/evaluate",
        json={
            "strategy_id": "does_not_exist",
            "symbol": "TRENDCO",
            "exchange": "NSE",
        },
    )
    assert bad_strat.status_code == 404

    bad_params = api_client.post(
        "/api/v1/research/signals/evaluate",
        json={
            "strategy_id": "trend_following_ema_macd",
            "symbol": "TRENDCO",
            "exchange": "NSE",
            "params": {"ema_fast": 30, "ema_slow": 10},
        },
    )
    assert bad_params.status_code == 422
