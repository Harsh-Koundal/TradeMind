"""Tests for Alembic migrations, DB CHECK constraints, and Decimal persistence."""

from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import Engine, create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import make_alembic_config
from trademind.db.models import (
    InstrumentRecord,
    PaperAccountRecord,
    PaperFillRecord,
    PaperOrderRecord,
)


def test_alembic_upgrade_downgrade_roundtrip(tmp_path: Path) -> None:
    db_url = f"sqlite+pysqlite:///{tmp_path / 'roundtrip.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine.begin() as conn:
            cfg = make_alembic_config(db_url, connection=conn)
            command.upgrade(cfg, "head")
            tables = set(inspect(conn).get_table_names())
            assert {
                "instruments",
                "paper_accounts",
                "paper_positions",
                "paper_orders",
                "paper_fills",
            }.issubset(tables)

            command.downgrade(cfg, "base")
            tables_after = set(inspect(conn).get_table_names())
            assert "paper_accounts" not in tables_after
            assert "paper_orders" not in tables_after

            command.upgrade(cfg, "head")
            assert "paper_accounts" in set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


def test_db_check_constraints_enforce_paper_mode_and_non_negative(
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_sqlite_engine

    with Session(engine) as session:
        bad_account = PaperAccountRecord(
            id=uuid4(),
            name="Illegal Live Account",
            execution_mode="LIVE",
            base_currency="USD",
            initial_cash_balance=Decimal("1000.0000"),
            cash_balance=Decimal("1000.0000"),
        )
        session.add(bad_account)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        neg_account = PaperAccountRecord(
            id=uuid4(),
            name="Negative Balance Account",
            execution_mode="PAPER",
            base_currency="USD",
            initial_cash_balance=Decimal("1000.0000"),
            cash_balance=Decimal("-10.0000"),
        )
        session.add(neg_account)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_orm_decimal_roundtrip_precision(
    migrated_sqlite_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_sqlite_engine
    account_id = uuid4()
    instrument_id = uuid4()
    order_id = uuid4()

    with Session(engine) as session:
        account = PaperAccountRecord(
            id=account_id,
            name="Primary Paper Account",
            execution_mode="PAPER",
            base_currency="USD",
            initial_cash_balance=Decimal("100000.1234"),
            cash_balance=Decimal("98147.6234"),
        )
        instrument = InstrumentRecord(
            id=instrument_id,
            symbol="MSFT",
            exchange="NASDAQ",
            name="Microsoft Corp.",
            asset_class="EQUITY",
            currency="USD",
        )
        order = PaperOrderRecord(
            id=order_id,
            account_id=account_id,
            instrument_id=instrument_id,
            client_order_id="paper-ord-0001",
            execution_mode="PAPER",
            side="BUY",
            order_type="LIMIT",
            status="FILLED",
            quantity=Decimal("10.125000"),
            limit_price=Decimal("185.2500"),
            currency="USD",
        )
        fill = PaperFillRecord(
            id=uuid4(),
            order_id=order_id,
            quantity=Decimal("10.125000"),
            price=Decimal("185.2500"),
            commission=Decimal("1.2500"),
            currency="USD",
        )
        session.add_all([account, instrument, order, fill])
        session.commit()

    with Session(engine) as session:
        loaded_account = session.get(PaperAccountRecord, account_id)
        loaded_order = session.get(PaperOrderRecord, order_id)
        assert loaded_account is not None
        assert loaded_order is not None
        assert isinstance(loaded_account.cash_balance, Decimal)
        assert loaded_account.cash_balance == Decimal("98147.6234")
        assert loaded_order.quantity == Decimal("10.125000")
        assert loaded_order.limit_price == Decimal("185.2500")
