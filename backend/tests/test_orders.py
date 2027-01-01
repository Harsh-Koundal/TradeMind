"""Exercise the HTTP boundary with a deterministic database quote stream."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings
from trademind.db.models import (
    InstrumentProviderMappingRecord,
    InstrumentRecord,
    MarketQuoteRecord,
    PaperFillRecord,
)
from trademind.main import create_app
from trademind.services import orders

ROOT = "/api/v1/orders"
PORT = "/api/v1/portfolio"


class Market:
    def __init__(self, engine: Engine, url: str):
        self.engine = engine
        self.url = url
        self.now = datetime(2027, 1, 1, 5, tzinfo=UTC)
        self.key = self.instrument("FIRST")
        self.quote(30)

    def instrument(self, symbol: str) -> UUID:
        key = uuid4()
        with Session(self.engine) as db, db.begin():
            db.add(
                InstrumentRecord(id=key, name=symbol, symbol=symbol, exchange="NSE", currency="INR")
            )
            db.flush()
            db.add(
                InstrumentProviderMappingRecord(
                    instrument_id=key,
                    provider="fixture",
                    exchange_segment="NSE",
                    provider_token=symbol,
                    trading_symbol=symbol,
                    lot_size=2,
                    tick_size=Decimal("0.05"),
                )
            )
        return key

    def quote(self, price: int, key: UUID | None = None, age: int = 0, stale: bool = False) -> None:
        self.now += timedelta(seconds=1)
        with Session(self.engine) as db, db.begin():
            db.add(
                MarketQuoteRecord(
                    instrument_id=key or self.key,
                    provider="fixture",
                    ltp=Decimal(price),
                    source_timestamp=self.now - timedelta(seconds=age),
                    fetched_at=self.now,
                    is_stale=stale,
                    freshness_reason="test",
                )
            )

    def client(self, **settings: object) -> TestClient:
        return TestClient(create_app(build_test_settings(self.url, **settings), engine=self.engine))

    def order(self, **kwargs: object) -> dict[str, object]:
        return {
            "client_order_id": str(uuid4()),
            "instrument_id": str(self.key),
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 4,
            **kwargs,
        }


@pytest.fixture()
def market(migrated_sqlite_engine: tuple[Engine, str], monkeypatch: pytest.MonkeyPatch) -> Market:
    m = Market(*migrated_sqlite_engine)
    monkeypatch.setattr(orders, "utc_now", lambda: m.now)
    return m


def test_duplicates_cash_and_validation(market: Market) -> None:
    m = market
    with m.client() as c:
        for data in (
            m.order(quantity=1),
            m.order(quantity=8),
            m.order(side="SELL"),
            m.order(order_type="LIMIT", limit_price="29.99"),
        ):
            assert c.post(ROOT, json=data).status_code == 409
        assert c.post(ROOT, json=m.order(order_type="LIMIT")).status_code == 422
        assert c.post(ROOT, json=m.order(execution_mode="LIVE")).status_code == 422
        request = m.order()
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda _: c.post(ROOT, json=request).status_code, range(2))) == [
                201,
                409,
            ]
        assert c.post(ROOT, json=m.order()).status_code == 409
        assert c.get(PORT).json()["available_cash"] == "80.0000"
        assert (
            c.post(
                PORT + "/transactions",
                json={"kind": "RELEASE_CASH", "amount": 1, "request_id": str(uuid4())},
            ).status_code
            == 409
        )
        assert len(c.get(PORT + "/ledger").json()) == 2
        assert len(c.get(ROOT).json()) == 1


def test_next_event_restart_fees_and_sale(market: Market) -> None:
    m = market
    settings = {"PAPER_FEE_BPS": 100, "PAPER_SPREAD_BPS": 100, "PAPER_SLIPPAGE_BPS": 50}
    with m.client(**settings) as c:
        order = c.post(ROOT, json=m.order()).json()
        path = ROOT + "/" + order["id"]
        assert c.post(ROOT + "/process").json()[0]["status"] == "PENDING"
        m.quote(5, age=1)
        m.quote(1, stale=True)
        m.quote(25)
        m.quote(20)
        assert c.post(ROOT + "/process").json()[0]["status"] == "PARTIALLY_FILLED"
        fill = c.get(path + "/fills").json()[0]
        assert fill["price"] == "25.2500"
        assert fill["commission"] == "0.5050"
        assert c.get(PORT).json()["reserved_cash"] == "61.2060"
    with m.client(**settings) as c:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert all(
                r.status_code == 200
                for r in pool.map(lambda _: c.post(ROOT + "/process"), range(2))
            )
        assert c.get(path).json()["status"] == "FILLED"
        assert len(c.get(path + "/fills").json()) == 2
        state = c.get(PORT).json()
        assert state["positions"][0]["cost_basis"] == "91.8090"
        assert state["reserved_cash"] == "0.0000"
        sell = c.post(ROOT, json=m.order(side="SELL")).json()
        assert c.post(ROOT, json=m.order(side="SELL")).status_code == 409
        assert (
            c.post(
                PORT + "/transactions",
                json={
                    "kind": "RELEASE_SHARES",
                    "quantity": 2,
                    "instrument_id": str(m.key),
                    "request_id": str(uuid4()),
                },
            ).status_code
            == 409
        )
        m.quote(30)
        assert c.post(ROOT + "/process").json()[0]["reserved_shares"] == "2.000000"
        assert c.post(ROOT + "/" + sell["id"] + "/cancel").json()["status"] == "CANCELLED"
        state = c.get(PORT).json()
        assert state["positions"][0]["available_shares"] == "2.000000"
        assert state["realized_pnl"] == "12.9015"
        assert sum(Decimal(e["fee"]) for e in c.get(PORT + "/ledger").json()) == Decimal("1.503")


def test_expiry_limit_and_emergency_stop(market: Market) -> None:
    m = market
    with m.client() as c:
        order = c.post(
            ROOT,
            json=m.order(
                order_type="LIMIT",
                limit_price=25,
                expires_at=(m.now + timedelta(seconds=2)).isoformat(),
            ),
        ).json()
        m.quote(26)
        assert c.post(ROOT + "/process").json()[0]["status"] == "PENDING"
        m.quote(24)
        assert c.get(ROOT + "/" + order["id"]).json()["status"] == "EXPIRED"
        assert c.get(PORT).json()["available_cash"] == "200.0000"
        assert c.post(ROOT, json=m.order()).status_code == 201
        assert c.put(ROOT + "/kill-switch", json={"enabled": True}).status_code == 200
    with m.client() as c:
        assert c.get(ROOT + "/kill-switch").json()["enabled"]
        assert c.get(PORT).json()["reserved_cash"] == "0.0000"
        assert c.post(ROOT, json=m.order()).status_code == 409
        assert c.post(ROOT + "/process").status_code == 409
        assert (
            c.post(
                PORT + "/transactions",
                json={
                    "kind": "BUY",
                    "quantity": 2,
                    "price": 1,
                    "instrument_id": str(m.key),
                    "request_id": str(uuid4()),
                },
            ).status_code
            == 409
        )
        assert c.put(ROOT + "/kill-switch", json={"enabled": False}).status_code == 200
        assert c.post(ROOT, json=m.order()).status_code == 201


def test_failure_rolls_back_fill_and_cursor(market: Market) -> None:
    m = market

    def fail(*args: object) -> None:
        raise RuntimeError("Injected failure after insert")

    with m.client() as c:
        order = c.post(ROOT, json=m.order()).json()
        path = ROOT + "/" + order["id"]
        m.quote(29)
        before = c.get(PORT).json()
        event.listen(PaperFillRecord, "after_insert", fail)
        try:
            with pytest.raises(RuntimeError, match="Injected failure"):
                c.post(ROOT + "/process")
        finally:
            event.remove(PaperFillRecord, "after_insert", fail)
        assert c.get(PORT).json() == before
        assert c.get(path).json()["status"] == "PENDING"
        assert c.get(path + "/fills").json() == []
        assert len(c.get(PORT + "/ledger").json()) == 2
        assert c.post(ROOT + "/process").json()[0]["status"] == "PARTIALLY_FILLED"
        assert c.post(ROOT + "/process").json()[0]["status"] == "PARTIALLY_FILLED"
        assert len(c.get(path + "/fills").json()) == 1


def test_exposure_positions_loss_and_staleness(market: Market) -> None:
    m = market
    other = m.instrument("SECOND")
    m.quote(10, other)
    with m.client(PAPER_MAX_POSITIONS=1, PAPER_MAX_SYMBOL_INR=130, PAPER_MAX_LOSS_INR=10) as c:
        assert c.post(ROOT, json=m.order()).status_code == 201
        assert "SYMBOL_LIMIT" in c.post(ROOT, json=m.order(quantity=2)).text
        assert "POSITION_LIMIT" in c.post(ROOT, json=m.order(instrument_id=str(other))).text
        m.quote(30)
        c.post(ROOT + "/process")
        m.quote(20)
        assert c.post(ROOT + "/process").json()[0]["closed_reason"] == "LOSS_LIMIT"
        assert "LOSS_LIMIT" in c.post(ROOT, json=m.order(quantity=2)).text
        m.now += timedelta(minutes=10)
        assert "STALE_QUOTE" in c.post(ROOT, json=m.order()).text


def test_gap_and_limit_improvement(market: Market) -> None:
    m = market
    with m.client(PAPER_MAX_EXPOSURE_INR=150) as c:
        assert c.post(ROOT, json=m.order()).status_code == 201
        assert "GROSS_LIMIT" in c.post(ROOT, json=m.order(quantity=2)).text
        m.quote(50)
        assert c.post(ROOT + "/process").json()[0]["closed_reason"] == "GROSS_LIMIT"
        assert (
            c.post(ROOT, json=m.order(quantity=2, order_type="LIMIT", limit_price=40)).status_code
            == 201
        )
        m.quote(41)
        assert c.post(ROOT + "/process").json()[0]["status"] == "PENDING"
        m.quote(35)
        assert c.post(ROOT + "/process").json()[0]["status"] == "FILLED"
        assert c.get(PORT).json()["available_cash"] == "130.0000"


def test_stale_quotes_and_price_gap(market: Market) -> None:
    m = market
    with m.client() as c:
        assert c.post(ROOT, json=m.order(quantity="2.0000001")).status_code == 422
        assert (
            c.post(ROOT, json=m.order(order_type="LIMIT", limit_price="30.00001")).status_code
            == 422
        )
        m.quote(30, age=121)
        assert "STALE_QUOTE" in c.post(ROOT, json=m.order()).text
        m.quote(30)
        assert c.post(ROOT, json=m.order()).status_code == 201
        m.quote(10)
        m.now += timedelta(minutes=3)
        assert c.post(ROOT + "/process").json()[0]["status"] == "PENDING"
        m.quote(100)
        assert c.post(ROOT + "/process").json()[0]["closed_reason"] == "INSUFFICIENT_CASH"
        assert c.get(PORT).json()["available_cash"] == "200.0000"


def test_overlapping_orders_preserve_individual_reservations(market: Market) -> None:
    m = market
    with m.client() as c:
        first = c.post(ROOT, json=m.order()).json()
        second = c.post(ROOT, json=m.order(quantity=2)).json()
        assert c.get(PORT).json()["reserved_cash"] == "180.0000"
        m.quote(31)
        c.post(ROOT + "/process")
        assert c.get(ROOT + "/" + second["id"]).json()["status"] == "FILLED"
        assert c.get(PORT).json()["reserved_cash"] == "60.0000"
        c.post(ROOT + "/" + first["id"] + "/cancel")
        assert c.get(PORT).json()["available_cash"] == "76.0000"
        assert c.get(PORT).json()["positions"][0]["quantity"] == "4.000000"
