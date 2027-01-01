"""End-to-end replay through the real momentum rules, adapter and immutable journal."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select, update
from sqlalchemy.orm import Session

from trademind.db.models import (
    BacktestRun,
    InstrumentProviderMappingRecord,
    InstrumentRecord,
    OHLCVCandleRecord,
    PaperAccountRecord,
    PortfolioEntry,
)
from trademind.domain.backtests import Execution, Point
from trademind.services.replay import performance

ROOT = "/api/v1/backtests"
START = datetime(2026, 1, 5, 4, tzinfo=UTC)
MOM = "momentum_roc_rsi_volume"
PARAMS = {
    "momentum_period": 2,
    "rsi_period": 2,
    "volume_period": 2,
    "rsi_buy_min": 1,
    "rsi_buy_max": 99,
    "rsi_sell_max": 90,
}
COSTS = {
    "fee_bps": 100,
    "buy_tax_bps": 200,
    "sell_tax_bps": 300,
    "spread_bps": 0,
    "slippage_bps": 0,
}


@pytest.fixture()
def history(migrated_sqlite_engine: tuple[Engine, str]) -> Engine:
    db_engine, _ = migrated_sqlite_engine
    with Session(db_engine) as db, db.begin():
        key = uuid4()
        db.add(InstrumentRecord(id=key, symbol="DEMO", exchange="NSE", name="Test", currency="INR"))
        db.flush()
        db.add(
            InstrumentProviderMappingRecord(
                instrument_id=key,
                provider="fixture",
                exchange_segment="NSE",
                provider_token="DEMO",
                trading_symbol="DEMO",
                tick_size=Decimal("0.05"),
                lot_size=1,
            )
        )
        for i, (opening, close) in enumerate(
            [(10, 10), (9, 9), (12, 12), (14, 11), (8, 8), (10, 9)]
        ):
            at = START + timedelta(minutes=i * 5)
            db.add(
                OHLCVCandleRecord(
                    instrument_id=key,
                    interval="FIVE_MINUTE",
                    open_time=at,
                    close_time=at + timedelta(minutes=5),
                    open=Decimal(opening),
                    close=Decimal(close),
                    high=Decimal(max(opening, close) + 1),
                    low=Decimal(min(opening, close) - 1),
                    volume=100,
                    provider="fixture",
                )
            )
    return db_engine


def payload(**changes: object) -> dict[str, object]:
    return {
        "symbol": "demo",
        "interval": "FIVE_MINUTE",
        "start": START.isoformat(),
        "end": (START + timedelta(minutes=30)).isoformat(),
        "starting_capital": "100",
        "strategies": {MOM: PARAMS},
        "costs": COSTS,
        **changes,
    }


def test_real_strategy_next_open_costs_and_isolation(
    api_client: TestClient, history: Engine
) -> None:
    c = api_client
    operational = c.get("/api/v1/portfolio").json()
    original = c.get("/api/v1/portfolio/ledger").json()
    response = c.post(ROOT, json=payload())
    assert response.status_code == 201, response.text
    report = response.json()
    result = report["results"][MOM]
    assert [p["signal"] for p in result["curve"]][:3] == [
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
        "BUY",
    ]
    assert [Decimal(f["price"]) for f in result["fills"]] == [14, 10]
    assert result["fills"][0]["at"] == report["inputs"]["bars"][3]["open_time"]
    metrics = result["metrics"]
    assert metrics["net_return_pct"] == "-4.8200"
    assert metrics["average_loss"] == metrics["expectancy"] == "-4.8200"
    assert metrics["turnover_pct"] == "24.0000"
    assert metrics["fees"] == "0.2400"
    assert metrics["taxes"] == "0.5800"
    assert metrics["win_rate_pct"] == "0.0000"
    assert report["results"]["cash_only"]["metrics"]["net_return_pct"] == "0.0000"
    assert report["results"]["buy_and_hold"]["metrics"]["ending_equity"] == "98.7000"
    assert result["excess_vs_hold_pct"] == "-3.5200"
    path = ROOT + "/" + report["id"]
    entries = c.get(path + "/ledger/" + MOM).json()
    assert [e["kind"] for e in entries] == ["OPEN", "BUY", "SELL"]
    assert sum(Decimal(e["cash_delta"]) for e in entries) == Decimal(metrics["ending_equity"])
    assert c.get(path + "/ledger/unknown").status_code == 404
    assert c.get("/api/v1/portfolio").json() == operational
    assert c.get("/api/v1/portfolio/ledger").json() == original
    assert c.get("/api/v1/orders").json() == []


def test_prefix_and_frozen_replay(api_client: TestClient, history: Engine) -> None:
    c = api_client
    short = c.post(ROOT, json=payload(end=(START + timedelta(minutes=19)).isoformat())).json()
    assert short["results"][MOM]["fills"] == []
    run = c.post(ROOT, json=payload()).json()
    assert run["results"][MOM]["curve"][:3] == short["results"][MOM]["curve"]
    path = ROOT + "/" + run["id"]
    assert c.get(path).json()["results"] == run["results"]
    assert len(c.get(ROOT + "?limit=1").json()) == 1
    with history.begin() as conn:
        conn.execute(update(OHLCVCandleRecord).values(volume=0))
    again = c.post(path + "/replay")
    assert again.status_code == 201, again.text
    copied = again.json()
    assert copied["fingerprint"] == run["fingerprint"]
    for name, outcome in run["results"].items():
        other = copied["results"][name]
        assert other["account_id"] != outcome["account_id"]
        for field in ("metrics", "fills", "curve"):
            assert other[field] == outcome[field]
    fresh = c.post(ROOT, json=payload()).json()
    assert fresh["fingerprint"] != run["fingerprint"]
    assert fresh["results"]["buy_and_hold"]["curve"][0]["rejected"] == "INSUFFICIENT_VOLUME"


def test_validation_risk_and_price_bounds(api_client: TestClient, history: Engine) -> None:
    c = api_client
    for req, status in [
        (payload(start=START.replace(tzinfo=None).isoformat()), 422),
        (payload(strategies={MOM: {"rsi_period": 0}}), 422),
        (payload(strategies={"other": {}}), 404),
        (payload(costs={"fee_bps": -1}), 422),
        (payload(symbol="UNKNOWN"), 404),
        (payload(end=START.isoformat()), 422),
        (payload(lots=2), 409),
    ]:
        assert c.post(ROOT, json=req).status_code == status
    assert c.get(ROOT).json() == []
    small = c.post(ROOT, json=payload(starting_capital=5)).json()
    assert small["results"][MOM]["curve"][3]["rejected"] == "INSUFFICIENT_CASH"
    extreme = c.post(ROOT, json=payload(costs={"slippage_bps": 1000, "spread_bps": 1000})).json()
    assert extreme["results"][MOM]["curve"][3]["rejected"] == "OUTSIDE_RANGE"
    both = c.post(ROOT, json=payload(strategies=None, costs={})).json()
    assert set(both["results"]) == {MOM, "trend_following_ema_macd", "cash_only", "buy_and_hold"}
    assert both["results"]["buy_and_hold"]["fills"][0]["price"] == "10.0500"


def test_atomic_failure(api_client: TestClient, history: Engine) -> None:
    def fail(*args: object) -> None:
        raise RuntimeError("save failed")

    event.listen(BacktestRun, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError, match="save failed"):
            api_client.post(ROOT, json=payload())
    finally:
        event.remove(BacktestRun, "before_insert", fail)
    with Session(history) as db:
        for table in (BacktestRun, PortfolioEntry, PaperAccountRecord):
            assert db.scalar(select(func.count()).select_from(table)) == 0


def test_metrics_drawdown_and_breakeven() -> None:
    curve = [
        Point(at=START + timedelta(minutes=i), equity=Decimal(value))
        for i, value in enumerate([90, 120, 90, 105])
    ]
    fills = [
        Execution(
            at=START,
            side="SELL",
            quantity=Decimal(1),
            price=Decimal(20),
            fee=Decimal(0),
            tax=Decimal(0),
            realized_pnl=Decimal(value),
        )
        for value in (8, -3, 0)
    ]
    metrics = performance(Decimal(100), curve, fills)
    assert metrics.max_drawdown_pct == 25
    assert metrics.average_profit == 8 and metrics.average_loss == -3
    assert metrics.win_rate_pct == Decimal("33.3333")
    assert metrics.expectancy == Decimal("1.6667")


def test_daily_labels_expiry_and_incomplete_session(
    api_client: TestClient, history: Engine
) -> None:
    midnight = datetime(2026, 1, 4, 18, 30, tzinfo=UTC)
    with Session(history) as db, db.begin():
        rows = db.scalars(select(OHLCVCandleRecord).order_by(OHLCVCandleRecord.open_time)).all()
        for index, row in enumerate(rows):
            row.interval = "ONE_DAY"
            row.open_time = midnight + timedelta(days=index)
            row.close_time = row.open_time + timedelta(minutes=375)
    response = api_client.post(
        ROOT,
        json=payload(
            interval="ONE_DAY",
            start=midnight.isoformat(),
            end=(midnight + timedelta(days=4, hours=12)).isoformat(),
            strategies={MOM: {**PARAMS, "signal_ttl_minutes": 5}},
        ),
    )
    assert response.status_code == 201, response.text
    report = response.json()
    assert len(report["inputs"]["bars"]) == 4
    assert report["inputs"]["bars"][0]["open_time"] == "2026-01-05T03:45:00Z"
    assert report["inputs"]["bars"][0]["close_time"] == "2026-01-05T10:00:00Z"
    assert report["results"][MOM]["curve"][3]["rejected"] == "EXPIRED"
    assert report["results"][MOM]["fills"] == []


def test_risk_limit_and_invalid_history(api_client: TestClient, history: Engine) -> None:
    with history.begin() as conn:
        conn.execute(update(OHLCVCandleRecord).values(open=30000, high=30001))
    report = api_client.post(ROOT, json=payload(starting_capital=50000)).json()
    assert report["results"]["buy_and_hold"]["curve"][0]["rejected"] == "SYMBOL_LIMIT"
    with history.begin() as conn:
        conn.execute(update(OHLCVCandleRecord).values(high=100))
    assert api_client.post(ROOT, json=payload()).status_code == 409


def test_early_close_cannot_expose_future_prices(api_client: TestClient, history: Engine) -> None:
    # The third bar generates a BUY. A bad timestamp must not make it visible
    # before the end of its declared five-minute interval.
    with history.begin() as conn:
        conn.execute(
            update(OHLCVCandleRecord)
            .where(OHLCVCandleRecord.open_time == START + timedelta(minutes=10))
            .values(close_time=START + timedelta(minutes=11))
        )
    response = api_client.post(ROOT, json=payload(end=(START + timedelta(minutes=12)).isoformat()))
    assert response.status_code == 409
    assert api_client.get(ROOT).json() == []


def test_reference_and_instrument_share_capture_time(
    api_client: TestClient, history: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(history) as db, db.begin():
        key = uuid4()
        db.add(
            InstrumentRecord(id=key, symbol="NIFTYBEES", exchange="NSE", name="Ref", currency="INR")
        )
        db.flush()
        for index in range(4):
            at = START + timedelta(minutes=index * 5)
            db.add(
                OHLCVCandleRecord(
                    instrument_id=key,
                    interval="FIVE_MINUTE",
                    open_time=at,
                    close_time=at + timedelta(minutes=5),
                    open=Decimal(10),
                    close=Decimal(10),
                    high=Decimal(11),
                    low=Decimal(9),
                    volume=100,
                    provider="fixture",
                )
            )
    times = iter([START + timedelta(minutes=19), START + timedelta(minutes=20)])
    monkeypatch.setattr("trademind.services.backtests.utc_now", lambda: next(times))
    response = api_client.post(ROOT, json=payload())
    assert response.status_code == 201, response.text
    inputs = response.json()["inputs"]
    assert len(inputs["bars"]) == len(inputs["reference"]) == 3
    assert inputs["bars"][-1]["close_time"] == inputs["reference"][-1]["close_time"]
