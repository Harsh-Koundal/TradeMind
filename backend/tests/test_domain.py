"""Tests for typed domain models, strict Decimal handling, and PAPER-only rules."""

import json
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from trademind.domain.enums import (
    AssetClass,
    Currency,
    ExecutionMode,
    OrderSide,
    OrderType,
)
from trademind.domain.models import Instrument, PaperAccount, PaperFill, PaperOrder
from trademind.domain.money import Money


def test_execution_mode_enum_only_contains_paper() -> None:
    assert [mode.value for mode in ExecutionMode] == ["PAPER"]


def test_money_rejects_float_nan_inf_and_bool() -> None:
    for bad_value in [10.5, float("nan"), float("inf"), "NaN", "Infinity", True, ""]:
        with pytest.raises(ValidationError):
            Money(amount=bad_value, currency=Currency.USD)  # type: ignore[arg-type]


def test_money_exact_decimal_arithmetic_and_json_string_serialization() -> None:
    price = Money(amount="0.1", currency=Currency.USD)
    bump = Money(amount="0.2", currency=Currency.USD)
    total = price.add(bump)
    assert total.amount == Decimal("0.3000")
    assert total.format_display() == "USD 0.30"

    serialized = json.loads(total.model_dump_json())
    assert serialized["amount"] == "0.3000"
    assert isinstance(serialized["amount"], str)

    product = Money(amount="123.45", currency=Currency.USD).multiply_quantity(Decimal("2.5"))
    assert product.amount == Decimal("308.6250")


def test_money_cross_currency_operation_rejected() -> None:
    usd = Money(amount="100", currency=Currency.USD)
    inr = Money(amount="100", currency=Currency.INR)
    with pytest.raises(ValueError, match="Currency mismatch"):
        usd.add(inr)


def test_instrument_normalizes_symbol_and_exchange() -> None:
    inst = Instrument(
        id=uuid4(),
        symbol=" aapl ",
        exchange=" nasdaq ",
        name="Apple Inc.",
        asset_class=AssetClass.EQUITY,
        currency=Currency.USD,
    )
    assert inst.symbol == "AAPL"
    assert inst.exchange == "NASDAQ"


def test_paper_account_enforces_paper_mode_and_non_negative_balance() -> None:
    account = PaperAccount(
        id=uuid4(),
        name="Local Paper Portfolio",
        initial_cash_balance="100000.00",  # type: ignore[arg-type]
        cash_balance="100000.00",  # type: ignore[arg-type]
    )
    assert account.execution_mode == ExecutionMode.PAPER
    assert account.cash_balance == Decimal("100000.0000")

    with pytest.raises(ValidationError):
        PaperAccount(
            id=uuid4(),
            name="Bad Mode",
            execution_mode="LIVE",  # type: ignore[arg-type]
            initial_cash_balance=Decimal("1000"),
            cash_balance=Decimal("1000"),
        )

    with pytest.raises(ValidationError):
        PaperAccount(
            id=uuid4(),
            name="Negative Cash",
            initial_cash_balance=Decimal("1000"),
            cash_balance=Decimal("-0.01"),
        )


def test_paper_order_validation_rules() -> None:
    order = PaperOrder(
        id=uuid4(),
        account_id=uuid4(),
        instrument_id=uuid4(),
        client_order_id="ord-001",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity="10.5",  # type: ignore[arg-type]
        limit_price="185.25",  # type: ignore[arg-type]
        currency=Currency.USD,
    )
    assert order.execution_mode == ExecutionMode.PAPER
    assert order.quantity == Decimal("10.500000")
    assert order.limit_price == Decimal("185.2500")

    # LIMIT order missing limit_price fails
    with pytest.raises(ValidationError, match="limit_price"):
        PaperOrder(
            id=uuid4(),
            account_id=uuid4(),
            instrument_id=uuid4(),
            client_order_id="ord-002",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal("1"),
            currency=Currency.USD,
        )

    # MARKET order with limit_price fails
    with pytest.raises(ValidationError, match="MARKET"):
        PaperOrder(
            id=uuid4(),
            account_id=uuid4(),
            instrument_id=uuid4(),
            client_order_id="ord-003",
            side=OrderSide.SELL,
            order_type=OrderType.MARKET,
            quantity=Decimal("1"),
            limit_price=Decimal("100"),
            currency=Currency.USD,
        )


def test_paper_fill_validation_rejects_float_and_negative_commission() -> None:
    with pytest.raises(ValidationError):
        PaperFill(
            id=uuid4(),
            order_id=uuid4(),
            quantity=1.5,  # type: ignore[arg-type]
            price=Decimal("100"),
            currency=Currency.USD,
        )
    with pytest.raises(ValidationError):
        PaperFill(
            id=uuid4(),
            order_id=uuid4(),
            quantity=Decimal("1"),
            price=Decimal("100"),
            commission=Decimal("-1"),
            currency=Currency.USD,
        )
