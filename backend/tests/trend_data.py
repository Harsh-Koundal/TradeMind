"""Synthetic completed closes for trend strategy and API scenarios."""

from decimal import Decimal


def bullish_closes(count: int) -> list[Decimal]:
    # Pullbacks keep RSI below 75. The final advance confirms positive MACD.
    price = Decimal("100")
    closes = []
    for i in range(count):
        price += Decimal("-1.4") if i % 4 == 3 else Decimal("1")
        closes.append(price)
    closes[-1] += Decimal("0.5")
    return closes
