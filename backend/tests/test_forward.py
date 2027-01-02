from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings
from trademind.db.models import (
    InstrumentProviderMappingRecord,
    InstrumentRecord,
    MarketQuoteRecord,
    PaperOrderRecord,
)
from trademind.main import create_app
from trademind.services import forward


def test_forward(
    migrated_sqlite_engine: tuple[Engine, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, url = migrated_sqlite_engine
    now = datetime(2026, 1, 4, 5, tzinfo=UTC)
    monkeypatch.setattr(forward, "utc_now", lambda: now)
    key = uuid4()
    with Session(engine) as db, db.begin():
        db.add(InstrumentRecord(id=key, name="Test", symbol="DEMO", currency="INR", exchange="NSE"))
        db.flush()
        db.add(
            InstrumentProviderMappingRecord(
                instrument_id=key,
                provider="angel_one",
                exchange_segment="NSE",
                provider_token="DEMO",
                trading_symbol="DEMO",
            )
        )
    settings = build_test_settings(url, PAPER_FEE_BPS=100)
    root = "/api/v1/forward-tests"
    plan = dict(
        instrument_id=str(key),
        capital="1000",
        rule="rule1",
        ai="ai1",
        ml="ml1",
        max_drawdown_pct="1",
        min_reliability_pct="5",
        min_closed_trades=1,
    )
    with TestClient(create_app(settings, engine=engine)) as client:
        for days in [59, 91]:
            assert client.post(root, json=dict(plan, days=days)).status_code == 422
        run = root + "/" + client.post(root, json=dict(plan, days=60)).json()["run_id"]
        path = run + "/sessions"
        assert client.get(run).json()["expected_sessions"] == 0
        for index, (price, action) in enumerate([(90, "BUY"), (100, "SELL"), (120, "HOLD")]):
            now += timedelta(days=1)
            quote = uuid4()
            with Session(engine) as db, db.begin():
                db.add(
                    MarketQuoteRecord(
                        id=quote,
                        instrument_id=key,
                        provider="angel_one",
                        ltp=Decimal(price),
                        source_timestamp=now,
                        fetched_at=now,
                        freshness_reason="ok",
                    )
                )
            batch = dict(
                quote_id=str(quote),
                rule=dict(version="rule1", action=action, reason="rule"),
                ai=dict(version="ai1", action="HOLD", reason="veto"),
                ml=dict(version="ml1", action="ERROR", reason="offline"),
            )
            if index == 0:
                assert client.post(path, json=dict(batch, ml=None)).status_code == 409
                now += timedelta(minutes=10)
                assert client.post(path, json=batch).status_code == 409
                now -= timedelta(minutes=10)
            assert client.post(path, json=batch).status_code == 201
            assert client.post(path, json=batch).status_code == 409
        rows = client.get(path).json()
        assert rows[0]["accounts"]["rule_ai"]["rejection"] == "NO_AGREEMENT"
        assert rows[0]["accounts"]["rule"]["fill_price"] is None
        assert Decimal(rows[1]["accounts"]["rule"]["fill_price"]) == 100
        result = client.get(run).json()["strategies"]
        assert result["rule"]["blockers"] == ["WINDOW_OPEN"]
        assert Decimal(result["rule"]["costs"]) == Decimal("2.2")
        assert Decimal(result["rule"]["net_return_pct"]) == Decimal("1.78")
        assert Decimal(result["rule"]["max_drawdown_pct"]) == Decimal("0.1")
        assert Decimal(result["rule"]["by_condition"]["UP"]["net_pnl"]) == Decimal("17.8")
        assert Decimal(result["ml"]["reliability_pct"]) == 0
        now += timedelta(days=61)
        assert client.post(path, json=batch).status_code == 409
        report = client.get(run).json()
        assert report["expected_sessions"] > 30
        assert report["strategies"]["rule"]["review"] == "MANUAL_REVIEW"
        assert report["strategies"]["rule_ai"]["review"] == "BLOCKED"
        with Session(engine) as db:
            assert db.scalar(select(PaperOrderRecord)) is None
