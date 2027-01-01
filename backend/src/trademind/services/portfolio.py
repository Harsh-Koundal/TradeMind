"""Single-user virtual accounting. Each public operation owns one transaction."""

from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trademind.core.config import Settings
from trademind.core.errors import ConflictError, NotFoundError
from trademind.db.models import InstrumentRecord as Instrument
from trademind.db.models import MarketQuoteRecord as Quote
from trademind.db.models import PaperAccountRecord as Account
from trademind.db.models import PaperOrderRecord as Order
from trademind.db.models import PaperPositionRecord as Position
from trademind.db.models import PortfolioEntry
from trademind.domain.money import MAX_ABS_MONEY, MAX_ABS_QUANTITY, MONEY_SCALE
from trademind.domain.portfolio import (
    CashPosting,
    Entry,
    Holding,
    Portfolio,
    SharePosting,
    TradePosting,
    Transaction,
)

ACCOUNT_ID = UUID("686ca67c-31a7-4f93-9495-669ff643c8e6")
ZERO = Decimal("0.0000")


def rounded(value: Decimal) -> Decimal:
    return value.quantize(MONEY_SCALE, rounding=ROUND_HALF_EVEN)


def new_entry(account_id: UUID, kind: str, request_id: UUID) -> PortfolioEntry:
    return PortfolioEntry(
        account_id=account_id,
        fee=ZERO,
        tax=ZERO,
        kind=kind,
        request_id=request_id,
        cash_delta=ZERO,
        reserved_cash_delta=ZERO,
        shares_delta=ZERO,
        reserved_shares_delta=ZERO,
        basis_delta=ZERO,
        realized_delta=ZERO,
    )


def lock_account(db: Session, settings: Settings) -> Account:
    # The insert also acquires SQLite's writer lock before any balance reads.
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    capital = settings.PORTFOLIO_STARTING_CAPITAL
    statement = (
        insert(Account)
        .values(
            id=ACCOUNT_ID,
            name="TradeMind virtual INR",
            execution_mode="PAPER",
            base_currency="INR",
            initial_cash_balance=capital,
            cash_balance=capital,
        )
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(Account.id)
    )
    created = db.scalar(statement)
    account = db.scalars(
        select(Account)
        .where(Account.id == ACCOUNT_ID)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if created:
        opening = new_entry(account.id, "OPEN", uuid4())
        opening.cash_delta = capital
        db.add(opening)
        db.flush()
    if account.base_currency != "INR" or account.execution_mode != "PAPER":
        raise ConflictError("Invalid virtual account.")
    return account


def _position(db: Session, instrument_id: UUID, *, releasing: bool) -> Position:
    instrument = db.get(Instrument, instrument_id)
    if not instrument or (
        not releasing and (instrument.currency != "INR" or not instrument.is_active)
    ):
        raise NotFoundError("Active INR instrument required.")
    position = db.scalar(
        select(Position)
        .where(Position.account_id == ACCOUNT_ID, Position.instrument_id == instrument_id)
        .execution_options(populate_existing=True)
    )
    if position is None:
        position = Position(
            account_id=ACCOUNT_ID,
            instrument_id=instrument_id,
            quantity=ZERO,
            reserved_shares=ZERO,
            average_cost=ZERO,
            cost_basis=ZERO,
            currency="INR",
        )
        db.add(position)
    return position


def book_trade(
    account: Account, position: Position, tx: TradePosting, entry: PortfolioEntry
) -> None:
    """Apply the same weighted-average cost and net cash deltas to any paper account."""
    charges = entry.fee + entry.tax
    amount = rounded(tx.quantity * tx.price) + (charges if tx.kind == "BUY" else -charges)
    if not ZERO < amount <= MAX_ABS_MONEY:
        raise ConflictError("Trade value outside supported precision.")
    entry.price = tx.price
    if tx.kind == "BUY":
        if tx.from_reserved:
            entry.reserved_cash_delta = -amount
        entry.cash_delta = -amount
        entry.shares_delta = tx.quantity
        entry.basis_delta = amount
    else:
        if tx.quantity > position.quantity:
            raise ConflictError("Insufficient shares.")
        if tx.from_reserved:
            entry.reserved_shares_delta = -tx.quantity
        entry.cash_delta = amount
        entry.shares_delta = -tx.quantity
        # Allocate from total carrying cost so a final sale clears all rounding residue.
        entry.basis_delta = -rounded(position.cost_basis * tx.quantity / position.quantity)
        entry.realized_delta = amount + entry.basis_delta
    account.cash_balance += entry.cash_delta
    account.realized_pnl += entry.realized_delta
    position.quantity += entry.shares_delta
    position.cost_basis += entry.basis_delta
    position.average_cost = (
        rounded(position.cost_basis / position.quantity) if position.quantity else ZERO
    )


def post(db: Session, settings: Settings, tx: Transaction) -> Entry:
    with db.begin(), localcontext() as ctx:
        ctx.prec = 48
        account = lock_account(db, settings)
        return apply_posting(db, account, tx)


def apply_posting(
    db: Session,
    account: Account,
    tx: Transaction,
    *,
    order_id: UUID | None = None,
    fee: Decimal = ZERO,
) -> Entry:
    """Caller holds the account lock until both journal and order changes commit."""
    if db.scalar(
        select(PortfolioEntry.sequence).where(
            PortfolioEntry.account_id == ACCOUNT_ID, PortfolioEntry.request_id == tx.request_id
        )
    ):
        raise ConflictError("Request already recorded.")
    entry = new_entry(account.id, tx.kind, tx.request_id)
    entry.order_id = order_id
    entry.fee = fee
    if account.kill_switch and not tx.kind.startswith("RELEASE"):
        raise ConflictError("Emergency stop enabled.")
    if isinstance(tx, CashPosting):
        entry.reserved_cash_delta = tx.amount if tx.kind == "RESERVE_CASH" else -tx.amount
    else:
        position = _position(db, tx.instrument_id, releasing=tx.kind == "RELEASE_SHARES")
        entry.instrument_id = tx.instrument_id
        if isinstance(tx, SharePosting):
            entry.reserved_shares_delta = (
                tx.quantity if tx.kind == "RESERVE_SHARES" else -tx.quantity
            )
        else:
            book_trade(account, position, tx, entry)
        position.reserved_shares += entry.reserved_shares_delta
        if order_id is None and entry.reserved_shares_delta < 0:
            held = (
                db.scalar(
                    select(func.sum(Order.reserved_shares)).where(
                        Order.account_id == ACCOUNT_ID,
                        Order.instrument_id == tx.instrument_id,
                        Order.reserved_shares > 0,
                    )
                )
                or ZERO
            )
            if position.reserved_shares < held:
                raise ConflictError("Shares reserved by an order.")
        if not ZERO <= position.reserved_shares <= position.quantity <= MAX_ABS_QUANTITY:
            raise ConflictError("Insufficient available or reserved shares, or quantity limit.")
        if max(position.cost_basis, position.average_cost) > MAX_ABS_MONEY:
            raise ConflictError("Cost exceeds supported precision.")
    account.reserved_cash += entry.reserved_cash_delta
    if order_id is None and entry.reserved_cash_delta < 0:
        held_cash = (
            db.scalar(
                select(func.sum(Order.reserved_cash)).where(
                    Order.account_id == ACCOUNT_ID, Order.reserved_cash > 0
                )
            )
            or ZERO
        )
        if account.reserved_cash < held_cash:
            raise ConflictError("Cash reserved by an order.")
    if not ZERO <= account.reserved_cash <= account.cash_balance <= MAX_ABS_MONEY:
        raise ConflictError("Insufficient available or reserved cash, or balance limit.")
    if abs(account.realized_pnl) > MAX_ABS_MONEY:
        raise ConflictError("Realized profit exceeds supported precision.")
    db.add(entry)
    db.flush()
    db.refresh(entry)
    return Entry.model_validate(entry)


def ledger(db: Session, settings: Settings, after: int, limit: int) -> list[Entry]:
    with db.begin():
        lock_account(db, settings)
        rows = db.scalars(
            select(PortfolioEntry)
            .where(PortfolioEntry.account_id == ACCOUNT_ID, PortfolioEntry.sequence > after)
            .order_by(PortfolioEntry.sequence)
            .limit(limit)
        )
        return [Entry.model_validate(row) for row in rows]


def snapshot(db: Session, settings: Settings) -> Portfolio:
    with db.begin(), localcontext() as ctx:
        ctx.prec = 48
        account = lock_account(db, settings)
        latest = (
            select(Quote.id)
            .where(
                Quote.instrument_id == Position.instrument_id,
                Quote.provider == settings.MARKET_DATA_PROVIDER.value,
            )
            .order_by(Quote.fetched_at.desc(), Quote.id.desc())
            .limit(1)
            .correlate(Position)
            .scalar_subquery()
        )
        rows = db.execute(
            select(Position, Instrument.symbol, Quote)
            .join(Instrument, Instrument.id == Position.instrument_id)
            .outerjoin(Quote, Quote.id == latest)
            .where(Position.account_id == ACCOUNT_ID, Position.quantity > 0)
            .order_by(Instrument.symbol)
            .execution_options(populate_existing=True)
        )
        holdings = []
        for p, symbol, quote in rows:
            value = rounded(p.quantity * quote.ltp) if quote else p.cost_basis
            holdings.append(
                Holding(
                    instrument_id=p.instrument_id,
                    symbol=symbol,
                    quantity=p.quantity,
                    reserved_shares=p.reserved_shares,
                    available_shares=p.quantity - p.reserved_shares,
                    average_cost=p.average_cost,
                    cost_basis=p.cost_basis,
                    quote_price=quote.ltp if quote else None,
                    quote_fetched_at=quote.fetched_at if quote else None,
                    market_value=value,
                    unrealized_pnl=value - p.cost_basis,
                )
            )
        return Portfolio(
            starting_capital=account.initial_cash_balance,
            available_cash=account.cash_balance - account.reserved_cash,
            reserved_cash=account.reserved_cash,
            realized_pnl=account.realized_pnl,
            unrealized_pnl=sum((h.unrealized_pnl for h in holdings), ZERO),
            equity=account.cash_balance + sum((h.market_value for h in holdings), ZERO),
            positions=holdings,
        )
