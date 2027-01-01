"""Exact Decimal helpers and strict Pydantic types for financial values.

Floating-point inputs (`float`) are explicitly rejected to prevent silent binary
rounding errors in balances, prices, commissions, and quantities.
"""

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, PlainSerializer, field_validator
from pydantic.functional_validators import BeforeValidator

from trademind.domain.enums import Currency

MONEY_SCALE = Decimal("0.0001")
DISPLAY_SCALE = Decimal("0.01")
QUANTITY_SCALE = Decimal("0.000001")
MAX_ABS_MONEY = Decimal("99999999999999.9999")
MAX_ABS_QUANTITY = Decimal("999999999999.999999")


def _parse_decimal(
    value: Any,
    *,
    scale: Decimal,
    max_abs: Decimal,
    field_label: str,
) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field_label} must be a Decimal, int, or numeric string, not bool.")
    if isinstance(value, float):
        raise ValueError(
            f"{field_label} must not be a float; pass Decimal or a decimal string "
            "to preserve precision."
        )

    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)):
        raw = value.strip() if isinstance(value, str) else value
        if raw == "":
            raise ValueError(f"{field_label} must not be empty.")
        try:
            dec = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"{field_label} is not a valid decimal value.") from exc
    else:
        raise ValueError(f"{field_label} must be a Decimal, int, or numeric string.")

    if not dec.is_finite():
        raise ValueError(f"{field_label} must be finite (NaN and Infinity are not allowed).")

    if abs(dec) > max_abs:
        raise ValueError(f"{field_label} exceeds supported precision bounds.")

    return dec.quantize(scale, rounding=ROUND_HALF_EVEN)


def parse_money_amount(value: Any) -> Decimal:
    """Validate and quantize a monetary amount to 4 decimal places."""
    return _parse_decimal(
        value,
        scale=MONEY_SCALE,
        max_abs=MAX_ABS_MONEY,
        field_label="money amount",
    )


def parse_quantity(value: Any) -> Decimal:
    """Validate and quantize a share/unit quantity to 6 decimal places."""
    return _parse_decimal(
        value,
        scale=QUANTITY_SCALE,
        max_abs=MAX_ABS_QUANTITY,
        field_label="quantity",
    )


def _format_decimal(value: Decimal) -> str:
    return format(value, "f")


MoneyAmount = Annotated[
    Decimal,
    BeforeValidator(parse_money_amount),
    PlainSerializer(_format_decimal, return_type=str, when_used="json"),
]

Quantity = Annotated[
    Decimal,
    BeforeValidator(parse_quantity),
    PlainSerializer(_format_decimal, return_type=str, when_used="json"),
]


class Money(BaseModel):
    """Immutable monetary value object pairing an exact Decimal amount with its currency."""

    model_config = ConfigDict(frozen=True)

    amount: MoneyAmount
    currency: Currency

    @field_validator("amount")
    @classmethod
    def _ensure_quantized(cls, value: Decimal) -> Decimal:
        return value.quantize(MONEY_SCALE, rounding=ROUND_HALF_EVEN)

    def _assert_same_currency(self, other: "Money") -> None:
        if self.currency != other.currency:
            raise ValueError(
                f"Currency mismatch: cannot combine {self.currency.value} and "
                f"{other.currency.value}."
            )

    def add(self, other: "Money") -> "Money":
        """Return the sum of two Money values in the same currency."""
        self._assert_same_currency(other)
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def subtract(self, other: "Money") -> "Money":
        """Return the difference of two Money values in the same currency."""
        self._assert_same_currency(other)
        return Money(amount=self.amount - other.amount, currency=self.currency)

    def multiply_quantity(self, quantity: Decimal) -> "Money":
        """Multiply a unit price/amount by a validated Decimal quantity."""
        qty = parse_quantity(quantity)
        return Money(amount=self.amount * qty, currency=self.currency)

    def format_display(self) -> str:
        """Format to 2 decimal places using banker's rounding (ROUND_HALF_EVEN)."""
        rounded = self.amount.quantize(DISPLAY_SCALE, rounding=ROUND_HALF_EVEN)
        return f"{self.currency.value} {rounded:,}"
