"""HTTP review with synthetic local quotes, no MCP or broker requests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from tests.conftest import build_test_settings
from trademind.api.deps import get_app_settings
from trademind.db.models import (
    InstrumentProviderMappingRecord,
    InstrumentRecord,
    MarketQuoteRecord,
    PaperAccountRecord,
    PaperOrderRecord,
)
from trademind.domain.enums import MarketDataProviderName
from trademind.services import handoff

ROOT = "/api/v1/paper-handoff"
NOW = datetime(2027, 1, 4, 5, tzinfo=UTC)
BUY = dict(
    account="123",
    action="place",
    symbol="NSE:TEST",
    side="BUY",
    quantity=2,
    kind="limit",
    price="100.05",
    stop_loss="95",
    take_profit="110",
    cash="300",
    shares=0,
    loss_used="0",
    other_exposure="0",
    other_positions=0,
)


@pytest.fixture()
def client(
    api_client: TestClient,
    migrated_sqlite_engine: tuple[Engine, str],
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    engine, url = migrated_sqlite_engine
    cfg = build_test_settings(url).model_copy(
        update={"MARKET_DATA_PROVIDER": MarketDataProviderName.ANGEL_ONE}
    )
    api_client.app.dependency_overrides[get_app_settings] = lambda: cfg
    monkeypatch.setattr(handoff, "utc_now", lambda: NOW)
    with Session(engine) as db, db.begin():
        key = uuid4()
        db.add(
            InstrumentRecord(id=key, name="Example", symbol="TEST", exchange="NSE", currency="INR")
        )
        db.flush()
        for provider in ("angel_one", "fixture"):
            db.add(
                InstrumentProviderMappingRecord(
                    instrument_id=key,
                    provider=provider,
                    exchange_segment="NSE",
                    provider_token="TEST",
                    trading_symbol="TEST",
                    lot_size=2,
                    tick_size=Decimal("0.05"),
                )
            )
            db.add(
                MarketQuoteRecord(
                    instrument_id=key,
                    provider=provider,
                    ltp=Decimal("100.05"),
                    source_timestamp=NOW,
                    fetched_at=NOW,
                    is_stale=False,
                    freshness_reason="ok",
                )
            )
    return api_client


@pytest.mark.parametrize(
    ("changes", "tool"),
    [
        ({}, "place_paper_order"),
        (dict(side="SELL", shares=4, stop_loss=None, take_profit=None), "place_paper_order"),
        (dict(action="modify", order_id="34", kind="stop"), "modify_paper_order"),
        (dict(action="cancel", order_id="34", cash="0"), "cancel_paper_orders"),
        (
            dict(
                action="close",
                kind="market",
                side="SELL",
                shares=2,
                price=None,
                stop_loss=None,
                take_profit=None,
            ),
            "close_paper_positions",
        ),
    ],
)
def test_gate(
    client: TestClient,
    changes: dict[str, object],
    tool: str,
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    ticket = {**BUY, **changes}
    res = client.post(ROOT + "/preview", json=ticket)
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    data = res.json()
    assert data["review"]["notional"] == "200.1000"
    if not changes:
        assert data["review"]["estimated_loss"] == "10.1000"
    payload = dict(intent=data["intent"], ticket=ticket, approved=True, access="verified")
    for override in [
        dict(approved=False),
        dict(ticket=dict(ticket, account="456")),
        dict(ticket=dict(ticket, quantity=4)),
        dict(intent=str(uuid4())),
        *(dict(access=a) for a in ["expired", "denied", "unavailable", "limited"]),
    ]:
        assert client.post(ROOT + "/approve", json={**payload, **override}).status_code == 409
    issued = client.post(ROOT + "/approve", json=payload)
    assert issued.status_code == 200
    assert tool in issued.json()["instruction"]
    assert client.post(ROOT + "/approve", json=payload).status_code == 409
    assert client.get(ROOT).json()["outstanding"] == data["intent"]
    assert client.post(ROOT + "/preview", json=ticket).status_code == 409
    resolution = dict(
        intent=data["intent"], checked=True, access="verified", outcome="rejected", account="123"
    )
    for change in [
        dict(checked=False),
        dict(access="expired"),
        dict(outcome="pending"),
        dict(outcome="unknown"),
        dict(account="456"),
    ]:
        assert client.post(ROOT + "/reconcile", json={**resolution, **change}).status_code == 409
    assert client.post(ROOT + "/reconcile", json=resolution).json()["outstanding"] is None
    assert client.post(ROOT + "/approve", json=payload).status_code == 409
    with Session(migrated_sqlite_engine[0]) as db:
        assert db.scalar(select(PaperOrderRecord)) is None
        assert db.scalar(select(PaperAccountRecord)) is None


@pytest.mark.parametrize(
    "bad",
    [
        dict(quantity=0),
        dict(quantity=1),
        dict(quantity=2.5),
        dict(symbol="TEST"),
        dict(symbol="NSE:UNKNOWN"),
        dict(cash="10"),
        dict(side="SELL", stop_loss=None, take_profit=None),
        dict(price="100.01"),
        dict(price="100.00001"),
        dict(price=100.05),
        dict(loss_used="995"),
        dict(other_exposure="100000"),
        dict(other_positions=10000),
        dict(stop_loss="120"),
        dict(action="modify"),
        dict(action="close"),
        dict(action="cancel"),
        dict(mode="LIVE"),
    ],
)
def test_reject(client: TestClient, bad: dict[str, object]) -> None:
    assert client.post(ROOT + "/preview", json={**BUY, **bad}).status_code in (409, 422)


def test_recheck_and_expiry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, migrated_sqlite_engine: tuple[Engine, str]
) -> None:
    first = client.post(ROOT + "/preview", json=BUY).json()
    approve = dict(intent=first["intent"], ticket=BUY, approved=True, access="verified")
    monkeypatch.setattr(handoff, "utc_now", lambda: NOW + timedelta(seconds=91))
    assert client.post(ROOT + "/approve", json=approve).status_code == 409
    monkeypatch.setattr(handoff, "utc_now", lambda: NOW)
    with Session(migrated_sqlite_engine[0]) as db, db.begin():
        db.execute(update(MarketQuoteRecord).values(ltp=Decimal("101")))
    assert client.post(ROOT + "/approve", json=approve).status_code == 409
    monkeypatch.setattr(handoff, "utc_now", lambda: NOW + timedelta(days=1))
    assert client.post(ROOT + "/preview", json=BUY).status_code == 409
    client.app.dependency_overrides.clear()
    monkeypatch.setattr(handoff, "utc_now", lambda: NOW)
    approve["intent"] = client.post(ROOT + "/preview", json=BUY).json()["intent"]
    assert client.post(ROOT + "/approve", json=approve).status_code == 409


@pytest.mark.parametrize("outcome", ["working", "filled", "cancelled", "not_sent"])
def test_latest_review_only(client: TestClient, outcome: str) -> None:
    old = client.post(ROOT + "/preview", json=BUY).json()["intent"]
    new = client.post(ROOT + "/preview", json=BUY).json()["intent"]
    args = dict(intent=old, approved=True, access="verified", ticket=BUY)
    assert client.post(ROOT + "/approve", json=args).status_code == 409
    args["intent"] = new
    assert client.post(ROOT + "/approve", json=args).status_code == 200
    check = dict(intent=new, outcome=outcome, access="verified", checked=True, account="123")
    assert client.post(ROOT + "/reconcile", json=check).status_code == 200
    assert client.post(ROOT + "/reconcile", json=check).status_code == 409


def test_concurrent_approval_issues_once(client: TestClient) -> None:
    intent = client.post(ROOT + "/preview", json=BUY).json()["intent"]
    approval = dict(intent=intent, ticket=BUY, approved=True, access="verified")

    def attempt() -> int:
        return client.post(ROOT + "/approve", json=approval).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(attempt) for _ in range(2)]
        assert sorted(call.result() for call in calls) == [200, 409]
    assert client.get(ROOT).json()["outstanding"] == intent
