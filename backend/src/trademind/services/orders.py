"""Paper OMS. The account lock serializes manual postings, fills and emergency stops."""

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trademind.core.config import Settings
from trademind.core.errors import ConflictError, NotFoundError
from trademind.db.base import utc_now
from trademind.db.models import InstrumentProviderMappingRecord as Mapping
from trademind.db.models import InstrumentRecord as Instrument
from trademind.db.models import MarketQuoteRecord as Quote
from trademind.db.models import PaperFillRecord as Fill
from trademind.db.models import PaperOrderRecord as Order
from trademind.db.models import PaperPositionRecord as Position
from trademind.domain.orders import FillView, OrderRequest, OrderView
from trademind.domain.portfolio import CashPosting, SharePosting, TradePosting
from trademind.domain.risk import Exposure, RiskEngine, RiskLimits
from trademind.services.paper_execution import PaperExecutionAdapter
from trademind.services.portfolio import ACCOUNT_ID, ZERO, apply_posting, lock_account, rounded

ACTIVE = ("PENDING", "PARTIALLY_FILLED")
MAX_ACTIVE = 200
EVENT = func.coalesce(Quote.source_timestamp, Quote.fetched_at)


def utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def event_time(q: Quote) -> datetime:
    return utc(q.source_timestamp or q.fetched_at)


def view(order: Order) -> OrderView:
    result = OrderView.model_validate(order)
    if order.closed_reason == "EXPIRED":
        result.status = "EXPIRED"
    result.created_at = utc(result.created_at)
    result.expires_at = utc(result.expires_at)
    return result


class OrderManagementSystem:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.provider = settings.MARKET_DATA_PROVIDER.value
        self.risk = RiskEngine(
            RiskLimits(
                settings.PAPER_MAX_EXPOSURE_INR,
                settings.PAPER_MAX_SYMBOL_INR,
                settings.PAPER_MAX_LOSS_INR,
                settings.PAPER_MAX_POSITIONS,
                timedelta(seconds=settings.MARKET_DATA_QUOTE_MAX_AGE_SECONDS),
            )
        )
        self.adapter = PaperExecutionAdapter(
            settings.PAPER_FEE_BPS,
            settings.PAPER_SPREAD_BPS,
            settings.PAPER_SLIPPAGE_BPS,
            settings.PAPER_LOTS_PER_EVENT,
        )

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self.db.begin(), localcontext() as ctx:
            ctx.prec = 48
            self.account = lock_account(self.db, self.settings)
            self.now = utc_now()
            self.active = list(
                self.db.scalars(
                    select(Order)
                    .where(
                        Order.account_id == ACCOUNT_ID,
                        Order.status.in_(ACTIVE),
                        Order.expires_at.is_not(None),
                    )
                    .order_by(Order.created_at, Order.id)
                    .execution_options(populate_existing=True)
                )
            )
            for order in self.active:
                if order.expires_at and utc(order.expires_at) <= self.now:
                    self._close(order, "EXPIRED")
            self.active = [o for o in self.active if o.status in ACTIVE]
            yield

    def _mapping(self, key: UUID) -> Mapping | None:
        return self.db.scalar(
            select(Mapping)
            .join(Instrument)
            .where(
                Mapping.instrument_id == key,
                Mapping.provider == self.provider,
                Instrument.currency == "INR",
                Instrument.is_active.is_(True),
            )
        )

    def _fresh(self, q: Quote) -> bool:
        return self.risk.fresh(self.now, event_time(q), utc(q.fetched_at), q.is_stale)

    def _exposure(
        self, key: UUID, quote: Quote, credit: Decimal, *, filling: bool
    ) -> Exposure | None:
        # Historical event processing must not use later marks.
        latest = (
            select(Quote.id)
            .where(
                Quote.instrument_id == Position.instrument_id,
                Quote.provider == self.provider,
                Quote.fetched_at <= (quote.fetched_at if filling else self.now),
                (event_time(quote) if filling else self.now) >= EVENT,
            )
            .order_by(EVENT.desc(), Quote.fetched_at.desc(), Quote.id.desc())
            .correlate(Position)
            .limit(1)
            .scalar_subquery()
        )
        rows = self.db.execute(
            select(Position, Quote)
            .outerjoin(Quote, Quote.id == latest)
            .where(Position.account_id == ACCOUNT_ID, Position.quantity > 0)
        )
        values: dict[UUID, Decimal] = defaultdict(Decimal)
        pnl = self.account.realized_pnl
        for position, mark in rows:
            if position.instrument_id == key:
                mark = quote
            if mark is None or not self._fresh(mark):
                return None
            value = rounded(mark.ltp * position.quantity)
            values[position.instrument_id] = value
            pnl += value - position.cost_basis
        for pending in self.active:
            if pending.reserved_cash:
                values[pending.instrument_id] += pending.reserved_cash
        values[key] -= credit
        return Exposure(sum(values.values(), ZERO), values[key], len(values), pnl)

    def _check(
        self,
        order: Order,
        q: Quote,
        mapping: Mapping,
        quantity: Decimal,
        cost: Decimal,
        credit: Decimal = ZERO,
    ) -> str | None:
        buy = order.side == "BUY"
        shares = ZERO
        if not buy:
            shares = (
                self.db.scalar(
                    select(Position.quantity - Position.reserved_shares).where(
                        Position.account_id == ACCOUNT_ID,
                        Position.instrument_id == order.instrument_id,
                    )
                )
                or ZERO
            )
            shares += order.reserved_shares
        return self.risk.check(
            stopped=self.account.kill_switch,
            buy=buy,
            quantity=quantity,
            lot=mapping.lot_size,
            tick=mapping.tick_size,
            limit=order.limit_price,
            cost=cost,
            available_cash=self.account.cash_balance - self.account.reserved_cash + credit,
            available_shares=shares,
            exposure=self._exposure(order.instrument_id, q, credit, filling=credit > 0)
            if buy
            else None,
        )

    def _prepare(self, request: OrderRequest) -> tuple[Order, Decimal]:
        if self.account.kill_switch:
            raise ConflictError("KILL_SWITCH")
        if self.db.scalar(select(Order.id).where(Order.client_order_id == request.client_order_id)):
            raise ConflictError("DUPLICATE_ORDER")
        if len(self.active) >= MAX_ACTIVE:
            raise ConflictError("ACTIVE_ORDER_LIMIT")
        expiry = utc(request.expires_at) if request.expires_at else self.now + timedelta(days=1)
        if expiry <= self.now:
            raise ConflictError("EXPIRED")
        key = request.instrument_id
        mapping = self._mapping(key)
        if not mapping:
            raise NotFoundError("Active mapped INR instrument required.")
        quote = self.db.scalar(
            select(Quote)
            .where(Quote.instrument_id == key, Quote.provider == self.provider)
            .order_by(Quote.fetched_at.desc(), Quote.id.desc())
            .limit(1)
        )
        if not quote or not self._fresh(quote):
            raise ConflictError("STALE_QUOTE")
        order = Order(
            id=uuid4(),
            account_id=ACCOUNT_ID,
            provider=self.provider,
            currency="INR",
            execution_mode="PAPER",
            status="PENDING",
            created_at=self.now,
            event_cursor=self.now,
            expires_at=expiry,
            filled_quantity=ZERO,
            reserved_cash=ZERO,
            reserved_shares=ZERO,
            **request.model_dump(exclude={"expires_at"}),
        )
        buy = order.side == "BUY"
        price = order.limit_price or self.adapter.price(quote.ltp, mapping.tick_size, buy)
        fee = self.adapter.fee(price, order.quantity, mapping.lot_size)
        cost = price * order.quantity + (fee if buy else -fee)
        reason = self._check(order, quote, mapping, order.quantity, cost)
        if reason:
            raise ConflictError(reason)
        return order, cost

    def preview(self, request: OrderRequest) -> None:
        """Run submission checks and discard even incidental expiry/account changes."""
        with self._transaction():
            self._prepare(request)
            self.db.rollback()

    def submit(self, request: OrderRequest) -> OrderView:
        with self._transaction():
            order, cost = self._prepare(request)
            key = order.instrument_id
            buy = order.side == "BUY"
            self.db.add(order)
            if buy:
                order.reserved_cash = cost
                apply_posting(
                    self.db,
                    self.account,
                    CashPosting(request_id=uuid4(), kind="RESERVE_CASH", amount=cost),
                    order_id=order.id,
                )
            else:
                order.reserved_shares = order.quantity
                apply_posting(
                    self.db,
                    self.account,
                    SharePosting(
                        request_id=uuid4(),
                        kind="RESERVE_SHARES",
                        quantity=order.quantity,
                        instrument_id=key,
                    ),
                    order_id=order.id,
                )
            return view(order)

    def _release_cash(self, order: Order, amount: Decimal) -> None:
        order.reserved_cash -= amount
        apply_posting(
            self.db,
            self.account,
            CashPosting(request_id=uuid4(), kind="RELEASE_CASH", amount=amount),
            order_id=order.id,
        )

    def _close(self, order: Order, reason: str) -> None:
        order.status = "CANCELLED"
        order.closed_reason = reason
        if order.reserved_cash:
            self._release_cash(order, order.reserved_cash)
        if order.reserved_shares:
            qty = order.reserved_shares
            order.reserved_shares = ZERO
            apply_posting(
                self.db,
                self.account,
                SharePosting(
                    request_id=uuid4(),
                    kind="RELEASE_SHARES",
                    instrument_id=order.instrument_id,
                    quantity=qty,
                ),
                order_id=order.id,
            )

    def _events(self) -> None:
        # Load each order's oldest unseen snapshot in one statement. Process
        # contemporaneous orders in acceptance order so rechecks see earlier fills.
        cutoff = self.now - self.risk.limits.quote_age
        next_id = (
            select(Quote.id)
            .where(
                Quote.instrument_id == Order.instrument_id,
                Quote.provider == Order.provider,
                Quote.fetched_at > Order.created_at,
                Quote.fetched_at.between(cutoff, self.now),
                Order.event_cursor < EVENT,
                EVENT.between(cutoff, self.now),
                Quote.is_stale.is_(False),
            )
            .order_by(EVENT, Quote.fetched_at, Quote.id)
            .limit(1)
            .correlate(Order)
            .scalar_subquery()
        )
        rows = self.db.execute(
            select(Order, Quote, Mapping, Instrument.is_active, Instrument.currency)
            .join(Instrument, Instrument.id == Order.instrument_id)
            .outerjoin(
                Mapping,
                (Mapping.instrument_id == Order.instrument_id)
                & (Mapping.provider == Order.provider),
            )
            .outerjoin(Quote, Quote.id == next_id)
            .where(Order.id.in_([o.id for o in self.active]))
            .order_by(EVENT, Order.created_at, Order.id)
        ).all()
        for order, q, mapping, active, currency in rows:
            if order.provider != self.provider:
                self._close(order, "PROVIDER_CHANGED")
            elif not mapping or not active or currency != "INR":
                self._close(order, "MAPPING_CHANGED")
            elif q:
                self._execute(order, q, mapping)

    def _execute(self, order: Order, q: Quote, mapping: Mapping) -> None:
        order.event_cursor = event_time(q)
        remaining = order.quantity - order.filled_quantity
        buy = order.side == "BUY"
        if remaining % mapping.lot_size:
            self._close(order, "INVALID_LOT")
            return
        match = self.adapter.match(
            buy=buy,
            ltp=q.ltp,
            tick=mapping.tick_size,
            lot=mapping.lot_size,
            remaining=remaining,
            limit=order.limit_price,
        )
        if match is None:
            return
        qty, price, fee = match
        credit = rounded(order.reserved_cash * qty / remaining)
        reason = self._check(order, q, mapping, qty, qty * price + (fee if buy else -fee), credit)
        if reason:
            self._close(order, reason)
            return
        # Return the slice before debiting actual cost. A gap can use free cash,
        # never another order's reservation. Both postings share this transaction.
        if buy:
            self._release_cash(order, credit)
        else:
            order.reserved_shares -= qty
        order.filled_quantity += qty
        order.status = "FILLED" if qty == remaining else "PARTIALLY_FILLED"
        apply_posting(
            self.db,
            self.account,
            TradePosting(
                request_id=uuid4(),
                instrument_id=order.instrument_id,
                kind="BUY" if buy else "SELL",
                quantity=qty,
                price=price,
                from_reserved=not buy,
            ),
            order_id=order.id,
            fee=fee,
        )
        self.db.add(
            Fill(
                order_id=order.id,
                quote_id=q.id,
                quantity=qty,
                price=price,
                commission=fee,
                currency="INR",
                filled_at=event_time(q),
            )
        )
        self.db.flush()

    def process(self) -> list[OrderView]:
        with self._transaction():
            if self.account.kill_switch:
                raise ConflictError("KILL_SWITCH")
            if self.active:
                self._events()
            return [view(o) for o in self.active]

    def switch(self, enabled: bool | None = None) -> bool:
        with self._transaction():
            if enabled is not None:
                self.account.kill_switch = enabled
                if enabled:
                    for order in self.active:
                        self._close(order, "KILL_SWITCH")
            return self.account.kill_switch

    def _get(self, key: UUID) -> Order:
        order = self.db.scalar(
            select(Order).where(
                Order.id == key, Order.account_id == ACCOUNT_ID, Order.expires_at.is_not(None)
            )
        )
        if not order:
            raise NotFoundError("Paper order not found.")
        return order

    def detail(self, key: UUID, cancel: bool = False) -> OrderView:
        with self._transaction():
            order = self._get(key)
            if cancel and order.status in ACTIVE:
                self._close(order, "USER")
            return view(order)

    def history(self, limit: int, offset: int) -> list[OrderView]:
        with self._transaction():
            return [
                view(o)
                for o in self.db.scalars(
                    select(Order)
                    .where(Order.account_id == ACCOUNT_ID, Order.expires_at.is_not(None))
                    .order_by(Order.created_at.desc(), Order.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ]

    def fills(self, key: UUID, limit: int, offset: int) -> list[FillView]:
        with self._transaction():
            self._get(key)
            return [
                FillView.model_validate(f)
                for f in self.db.scalars(
                    select(Fill)
                    .where(Fill.order_id == key)
                    .order_by(Fill.filled_at, Fill.id)
                    .limit(limit)
                    .offset(offset)
                )
            ]
