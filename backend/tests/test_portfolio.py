"""Portfolio reconciliation, reservation isolation and concurrency."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings
from trademind.db.base import utc_now
from trademind.db.models import InstrumentRecord, MarketQuoteRecord
from trademind.services.portfolio import snapshot

ROOT = "/api/v1/portfolio"


@pytest.fixture()
def instrument(migrated_sqlite_engine: tuple[Engine, str]) -> str:
    engine, _ = migrated_sqlite_engine
    key = uuid4()
    with Session(engine) as db, db.begin():
        db.add(InstrumentRecord(id=key, symbol="TEST", exchange="NSE", name="Test", currency="INR"))
    return str(key)


def record(client: TestClient, kind: str, status: int = 201, **fields: object) -> None:
    response = client.post(
        ROOT + "/transactions", json={"request_id": str(uuid4()), "kind": kind, **fields}
    )
    assert response.status_code == status, response.text


def test_reconciliation(
    api_client: TestClient, instrument: str, migrated_sqlite_engine: tuple[Engine, str]
) -> None:
    c = api_client
    engine, _ = migrated_sqlite_engine
    assert c.get(ROOT).json()["available_cash"] == "200.0000"
    record(c, "RESERVE_CASH", amount="120")
    record(c, "BUY", 409, instrument_id=instrument, quantity=3, price=30)
    record(c, "BUY", instrument_id=instrument, quantity=3, price=30, from_reserved=True)
    record(c, "RELEASE_CASH", amount=10)
    record(c, "BUY", instrument_id=instrument, quantity=1, price="30.0001")
    record(c, "RESERVE_SHARES", instrument_id=instrument, quantity=3)
    record(c, "SELL", 409, instrument_id=instrument, quantity=2, price=40)
    record(c, "SELL", instrument_id=instrument, quantity=1, price=40, from_reserved=True)
    record(c, "RELEASE_SHARES", instrument_id=instrument, quantity=1)
    assert c.get(ROOT).json()["equity"] == "210.0000"
    with Session(engine) as db, db.begin():
        db.add(
            MarketQuoteRecord(
                instrument_id=UUID(instrument),
                provider="fixture",
                fetched_at=utc_now(),
                ltp=Decimal(35),
                freshness_reason="test",
            )
        )
    state = c.get(ROOT).json()
    p = state["positions"][0]
    assert p["available_shares"] == "2.000000"
    assert state["available_cash"] == "99.9999"
    assert state["realized_pnl"] == "10.0000"
    assert state["unrealized_pnl"] == "14.9999"
    assert state["equity"] == "224.9999"
    entries = c.get(ROOT + "/ledger").json()
    assert len(entries) == 8
    assert (
        c.get(ROOT + "/ledger", params={"after": entries[0]["sequence"], "limit": 2}).json()
        == entries[1:3]
    )

    def total(key: str) -> Decimal:
        return sum((Decimal(e[key]) for e in entries), Decimal(0))

    assert total("cash_delta") == Decimal(state["available_cash"]) + Decimal(state["reserved_cash"])
    assert total("reserved_cash_delta") == Decimal(state["reserved_cash"])
    assert total("shares_delta") == Decimal(p["quantity"])
    assert total("reserved_shares_delta") == Decimal(p["reserved_shares"])
    assert total("basis_delta") == Decimal(p["cost_basis"])
    assert total("realized_delta") == Decimal(state["realized_pnl"])
    assert Decimal(state["equity"]) == 200 + total("realized_delta") + Decimal(
        state["unrealized_pnl"]
    )
    record(c, "SELL", instrument_id=instrument, quantity=1, price=20, from_reserved=True)
    record(c, "SELL", instrument_id=instrument, quantity=2, price=20)
    closed = c.get(ROOT).json()
    assert closed["positions"] == []
    assert closed["realized_pnl"] == "-20.0001"
    assert closed["equity"] == "179.9999"


def test_guardrails(
    api_client: TestClient, instrument: str, migrated_sqlite_engine: tuple[Engine, str]
) -> None:
    c = api_client
    for amount in (0, -1, 0.5, "NaN", "0.00001"):
        record(c, "RESERVE_CASH", 422, amount=amount)
    record(c, "SELL", 409, instrument_id=instrument, quantity=1, price=30)
    record(c, "BUY", 409, instrument_id=instrument, quantity=1, price=30, from_reserved=True)
    record(c, "RELEASE_CASH", 409, amount=1)
    record(c, "BUY", 404, instrument_id=str(uuid4()), quantity=1, price=1)
    key = str(uuid4())
    record(c, "BUY", request_id=key, instrument_id=instrument, quantity=1, price=30)
    record(c, "BUY", 409, request_id=key, instrument_id=instrument, quantity=1, price=30)
    assert len(c.get(ROOT + "/ledger").json()) == 2
    engine, _ = migrated_sqlite_engine
    for sql in (
        "UPDATE portfolio_ledger SET cash_delta=0",
        "DELETE FROM portfolio_ledger",
        "UPDATE paper_accounts SET reserved_cash=201",
        "UPDATE paper_positions SET reserved_shares=2",
    ):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.exec_driver_sql(sql)


def test_concurrent_postings(api_client: TestClient, instrument: str) -> None:
    def submit(kind: str) -> int:
        return api_client.post(
            ROOT + "/transactions",
            json={
                "request_id": str(uuid4()),
                "kind": kind,
                "instrument_id": instrument,
                "quantity": 1,
                "price": 150,
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        for kind in ("BUY", "SELL"):
            assert sorted(pool.map(submit, [kind, kind])) == [201, 409]
    assert api_client.get(ROOT).json()["available_cash"] == "200.0000"
    assert len(api_client.get(ROOT + "/ledger").json()) == 3


def test_capital_once(migrated_sqlite_engine: tuple[Engine, str]) -> None:
    engine, url = migrated_sqlite_engine
    with pytest.raises(ValidationError):
        build_test_settings(url, PORTFOLIO_STARTING_CAPITAL="-1")
    for capital in ("123.4567", "300"):
        with Session(engine) as db:
            settings = build_test_settings(url, PORTFOLIO_STARTING_CAPITAL=capital)
            assert snapshot(db, settings).equity == Decimal("123.4567")
