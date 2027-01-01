"""Historical, long-only event replay. No database reads or wall clock access."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from trademind.core.errors import ConflictError
from trademind.db.models import PaperAccountRecord as Account
from trademind.db.models import PaperPositionRecord as Position
from trademind.domain.backtests import Execution, Inputs, Outcome, Performance, Point
from trademind.domain.money import MAX_ABS_MONEY, parse_quantity
from trademind.domain.portfolio import TradePosting
from trademind.domain.risk import Exposure, RiskEngine, RiskLimits
from trademind.research.models import CompletedCandleBar, SignalAction, SignalStatus
from trademind.research.strategies.base import ResearchStrategy
from trademind.services.paper_execution import PaperExecutionAdapter
from trademind.services.portfolio import ZERO, book_trade, new_entry, rounded


@dataclass
class SimulatedClock:
    now: datetime

    def advance(self, at: datetime) -> None:
        if at < self.now:
            raise ConflictError("Overlapping or unordered historical candles.")
        self.now = at


def performance(capital: Decimal, curve: list[Point], fills: list[Execution]) -> Performance:
    peak = capital
    drawdown = ZERO
    for point in curve:
        peak = max(peak, point.equity)
        drawdown = max(drawdown, (peak - point.equity) / peak)
    pnl = [fill.realized_pnl for fill in fills if fill.side == "SELL"]
    wins = [value for value in pnl if value > 0]
    losses = [value for value in pnl if value < 0]

    def mean(values: list[Decimal]) -> Decimal | None:
        return rounded(sum(values, ZERO) / len(values)) if values else None

    turnover = sum((fill.price * fill.quantity for fill in fills), ZERO)
    equity = curve[-1].equity
    return Performance(
        ending_equity=rounded(equity),
        net_return_pct=rounded((equity - capital) * 100 / capital),
        max_drawdown_pct=rounded(drawdown * 100),
        turnover_pct=rounded(turnover * 100 / capital),
        closed_trades=len(pnl),
        win_rate_pct=rounded(Decimal(len(wins) * 100) / len(pnl)) if pnl else None,
        average_profit=mean(wins),
        average_loss=mean(losses),
        expectancy=mean(pnl),
        fees=sum((fill.fee for fill in fills), ZERO),
        taxes=sum((fill.tax for fill in fills), ZERO),
    )


@dataclass(frozen=True)
class Intent:
    buy: bool
    expires: datetime | None


class Replay:
    """A fresh account and journal per strategy or benchmark, persisted only on success."""

    def __init__(self, inputs: Inputs) -> None:
        self.data = inputs
        self.clock = SimulatedClock(inputs.start)
        self.risk = RiskEngine(
            RiskLimits(
                inputs.gross_limit,
                inputs.symbol_limit,
                inputs.loss_limit,
                inputs.position_limit,
                timedelta(0),
            )
        )
        costs = inputs.costs
        self.adapter = PaperExecutionAdapter(
            costs.fee_bps, costs.spread_bps, costs.slippage_bps, inputs.lots
        )
        key = uuid4()
        self.account = Account(
            id=key,
            name=f"Replay {key}",
            execution_mode="PAPER",
            base_currency="INR",
            initial_cash_balance=inputs.capital,
            cash_balance=inputs.capital,
            reserved_cash=ZERO,
            realized_pnl=ZERO,
            created_at=inputs.start,
            updated_at=inputs.end,
        )
        self.position = Position(
            account_id=key,
            instrument_id=inputs.instrument_id,
            currency="INR",
            quantity=ZERO,
            reserved_shares=ZERO,
            cost_basis=ZERO,
            average_cost=ZERO,
            updated_at=inputs.start,
        )
        opening = new_entry(key, "OPEN", uuid4())
        opening.cash_delta = inputs.capital
        opening.created_at = inputs.start
        self.ledger = [opening]
        self.curve: list[Point] = []
        self.fills: list[Execution] = []

    def _candidate(self, intent: Intent, opening: Decimal) -> Execution | str:
        """Only the opening print and state carried forward are known here."""
        if intent.expires is not None and self.clock.now >= intent.expires:
            return "EXPIRED"
        data = self.data
        buy = intent.buy
        lot = data.lot_size
        qty = Decimal(data.lots * lot) if buy else self.position.quantity
        match = self.adapter.match(
            buy=buy, ltp=opening, tick=data.tick_size, lot=lot, remaining=qty, limit=None
        )
        if match is None:
            return "UNMATCHED"
        quantity, price, fee = match
        quantity = parse_quantity(quantity)
        fee = rounded(fee)
        rate = data.costs.buy_tax_bps if buy else data.costs.sell_tax_bps
        tax = rounded(price * quantity * rate / 10000)
        cost = price * quantity + (fee + tax if buy else -fee - tax)
        value = self.position.quantity * opening
        reason = self.risk.check(
            stopped=False,
            buy=buy,
            quantity=quantity,
            lot=lot,
            tick=data.tick_size,
            limit=None,
            cost=cost,
            available_cash=self.account.cash_balance,
            available_shares=self.position.quantity,
            exposure=Exposure(
                value, value, 1, self.account.realized_pnl + value - self.position.cost_basis
            ),
        )
        if reason:
            return reason
        return Execution(
            at=self.clock.now,
            side="BUY" if buy else "SELL",
            quantity=quantity,
            price=price,
            fee=fee,
            tax=tax,
            realized_pnl=ZERO,
        )

    def _settle(self, fill: Execution, bar: CompletedCandleBar) -> str | None:
        # Range and total volume only veto a fixed candidate at close. They
        # never improve its price or determine an order at the prior close.
        if fill.quantity > bar.volume:
            return "INSUFFICIENT_VOLUME"
        if not bar.low <= fill.price <= bar.high:
            return "OUTSIDE_RANGE"
        tx = TradePosting(
            kind=fill.side,
            request_id=uuid4(),
            instrument_id=self.data.instrument_id,
            quantity=fill.quantity,
            price=fill.price,
        )
        entry = new_entry(self.account.id, tx.kind, tx.request_id)
        entry.instrument_id = tx.instrument_id
        entry.created_at = self.clock.now
        entry.fee = fill.fee
        entry.tax = fill.tax
        book_trade(self.account, self.position, tx, entry)
        if (
            max(
                self.account.cash_balance,
                abs(self.account.realized_pnl),
                self.position.average_cost,
            )
            > MAX_ABS_MONEY
        ):
            raise ConflictError("Replay exceeds ledger precision.")
        self.position.updated_at = self.clock.now
        self.ledger.append(entry)
        fill.realized_pnl = rounded(entry.realized_delta)
        self.fills.append(fill)
        return None

    def run(self, strategy: ResearchStrategy | None = None, *, hold: bool = False) -> Outcome:
        data = self.data
        params = (
            strategy.parse_params(data.strategies[strategy.strategy_id].params)
            if strategy
            else None
        )
        pending = Intent(True, None) if hold else None
        completed: list[CompletedCandleBar] = []
        reference: list[CompletedCandleBar] = []
        for bar in data.bars:
            self.clock.advance(bar.open_time)
            candidate = self._candidate(pending, bar.open) if pending else None
            pending = None
            self.clock.advance(bar.close_time)
            rejected = (
                self._settle(candidate, bar) if isinstance(candidate, Execution) else candidate
            )
            equity = rounded(self.account.cash_balance + self.position.quantity * bar.close)
            point = Point(at=self.clock.now, equity=equity, rejected=rejected)
            self.curve.append(point)
            if not strategy:
                continue
            completed.append(bar)
            while len(reference) < len(data.reference):
                next_bar = data.reference[len(reference)]
                if next_bar.close_time > self.clock.now:
                    break
                reference.append(next_bar)
            signal = strategy.evaluate(
                symbol=data.symbol,
                exchange=data.exchange,
                interval=data.interval,
                as_of_utc=self.clock.now,
                candles=tuple(completed),
                params=params,
                benchmark_candles=tuple(reference) or None,
            )
            if signal.status != SignalStatus.ACTIVE:
                point.signal = signal.status.value
                continue
            point.signal = signal.action.value
            if signal.action == SignalAction.BUY and not self.position.quantity:
                pending = Intent(True, signal.expires_at)
            elif signal.action == SignalAction.SELL and self.position.quantity:
                pending = Intent(False, signal.expires_at)
        metrics = performance(data.capital, self.curve, self.fills)
        return Outcome(
            account_id=self.account.id,
            metrics=metrics,
            curve=self.curve,
            fills=self.fills,
            excess_vs_cash_pct=metrics.net_return_pct,
            excess_vs_hold_pct=ZERO,
        )
