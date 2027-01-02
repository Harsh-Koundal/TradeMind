"""Local human review only. This module has no network client or order submission path."""

from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from trademind.core.config import Settings
from trademind.core.errors import ConflictError
from trademind.db.base import utc_now
from trademind.db.models import HandoffGuard as Guard
from trademind.db.models import InstrumentProviderMappingRecord as Mapping
from trademind.db.models import InstrumentRecord as Instrument
from trademind.db.models import MarketQuoteRecord as Quote
from trademind.db.models import PaperAccountRecord
from trademind.domain.money import MAX_ABS_MONEY, MoneyAmount
from trademind.domain.risk import Exposure, RiskEngine, RiskLimits
from trademind.services.orders import utc
from trademind.services.portfolio import ACCOUNT_ID

Identifier = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]
Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,13})(\.[0-9]{1,4})?$")]
Access = Literal["verified", "expired", "denied", "unavailable", "limited", "unverified"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Ticket(Contract):
    account: Identifier
    action: Literal["place", "modify", "cancel", "close"]
    symbol: str = Field(pattern=r"^NSE:[A-Z0-9][A-Z0-9&._-]{0,30}$")
    side: Literal["BUY", "SELL"]
    quantity: int = Field(strict=True, gt=0, le=999999999)
    kind: Literal["market", "limit", "stop"]
    order_id: Identifier | None = None
    price: Amount | None = None
    stop_loss: Amount | None = None
    take_profit: Amount | None = None
    # Independent user-defined planning constraints, never an MCP account import.
    cash: Amount
    shares: int = Field(strict=True, ge=0, le=999999999)
    loss_used: Amount
    other_exposure: Amount
    other_positions: int = Field(strict=True, ge=0, le=10000)


class Review(Contract):
    ticket: Ticket
    provider: str
    quote_id: UUID
    as_of: datetime
    reference: MoneyAmount
    notional: MoneyAmount
    estimated_loss: MoneyAmount
    maximum_loss: MoneyAmount
    lot: int
    tick: MoneyAmount
    tool: str


class Preview(Contract):
    intent: UUID
    expires: datetime
    review: Review


class Approval(Contract):
    intent: UUID
    ticket: Ticket
    approved: StrictBool
    access: Access


class Resolution(Contract):
    intent: UUID
    account: Identifier
    checked: StrictBool
    access: Access
    outcome: Literal["pending", "unknown", "working", "filled", "rejected", "cancelled", "not_sent"]


class State(Contract):
    mode: Literal["PAPER"] = "PAPER"
    connection: Literal["external_only"] = "external_only"
    outstanding: UUID | None = None


TOOLS = {
    "place": "place_paper_order",
    "modify": "modify_paper_order",
    "cancel": "cancel_paper_orders",
    "close": "close_paper_positions",
}


def state(db: Session) -> State:
    return State(outstanding=db.scalar(select(Guard.intent).where(Guard.unresolved.is_(True))))


def risk_review(db: Session, cfg: Settings, t: Ticket, now: datetime) -> Review:
    if (t.action in {"modify", "cancel"}) != (t.order_id is not None):
        raise ConflictError("Specify one order ID only for modification or cancellation.")
    if (t.kind == "market") != (t.price is None) or (t.action == "modify" and t.kind == "market"):
        raise ConflictError("Limit and stop need a price. Market orders cannot be modified.")
    buy = t.side == "BUY"
    if t.action == "close" and (buy or t.kind != "market"):
        raise ConflictError("Close requires a market sale of long shares.")
    if not buy and (t.stop_loss or t.take_profit):
        raise ConflictError("Long-only exits cannot add brackets.")
    provider = cfg.MARKET_DATA_PROVIDER.value
    mapping = db.scalar(
        select(Mapping)
        .join(Instrument, Instrument.id == Mapping.instrument_id)
        .where(
            Instrument.exchange == "NSE",
            Instrument.symbol == t.symbol[4:],
            Instrument.currency == "INR",
            Instrument.asset_class == "EQUITY",
            Instrument.is_active.is_(True),
            Mapping.provider == provider,
        )
    )
    if not mapping:
        raise ConflictError("Unknown active NSE equity. Sync the independent catalog first.")
    q = db.scalar(
        select(Quote)
        .where(Quote.instrument_id == mapping.instrument_id, Quote.provider == provider)
        .order_by(Quote.fetched_at.desc(), Quote.id.desc())
        .limit(1)
    )
    risk = RiskEngine(
        RiskLimits(
            cfg.PAPER_MAX_EXPOSURE_INR,
            cfg.PAPER_MAX_SYMBOL_INR,
            cfg.PAPER_MAX_LOSS_INR,
            cfg.PAPER_MAX_POSITIONS,
            timedelta(seconds=cfg.MARKET_DATA_QUOTE_MAX_AGE_SECONDS),
        )
    )
    if (
        not q
        or not q.source_timestamp
        or not risk.fresh(now, utc(q.source_timestamp), utc(q.fetched_at), q.is_stale)
    ):
        raise ConflictError("Refresh the independent quote. Missing, stale or future timestamp.")
    tick = mapping.tick_size
    if t.quantity % mapping.lot_size or any(
        v is not None and (Decimal(v) <= 0 or Decimal(v) % tick)
        for v in (t.price, t.stop_loss, t.take_profit)
    ):
        raise ConflictError("Invalid lot or tick increment.")
    entry = Decimal(t.price) if t.price else q.ltp
    stop = Decimal(t.stop_loss) if t.stop_loss else Decimal(0)
    if stop >= entry or (t.take_profit and Decimal(t.take_profit) <= entry):
        raise ConflictError("Long stop-loss must be below entry and take-profit above.")
    amount = entry * t.quantity
    if amount > MAX_ABS_MONEY:
        raise ConflictError("INVALID_NOTIONAL")
    opening = buy and t.action != "cancel"
    loss = (entry - stop) * t.quantity if opening else Decimal(0)
    if t.action != "cancel":
        symbol = q.ltp * t.shares
        reason = risk.check(
            stopped=bool(
                db.scalar(
                    select(PaperAccountRecord.kill_switch).where(
                        PaperAccountRecord.id == ACCOUNT_ID
                    )
                )
            ),
            buy=buy,
            quantity=Decimal(t.quantity),
            lot=mapping.lot_size,
            tick=tick,
            limit=Decimal(t.price) if t.price else None,
            cost=amount,
            available_cash=Decimal(t.cash),
            available_shares=Decimal(t.shares),
            exposure=Exposure(
                symbol + Decimal(t.other_exposure),
                symbol,
                t.other_positions + 1,
                -Decimal(t.loss_used),
            ),
        )
        if reason:
            raise ConflictError(reason)
        if opening and loss + Decimal(t.loss_used) > risk.limits.loss:
            raise ConflictError("LOSS_LIMIT")
    return Review(
        ticket=t,
        provider=provider,
        quote_id=q.id,
        as_of=utc(q.source_timestamp),
        reference=q.ltp,
        notional=amount,
        estimated_loss=loss,
        maximum_loss=amount if opening else Decimal(0),
        lot=mapping.lot_size,
        tick=tick,
        tool=TOOLS[t.action],
    )


def digest(intent: UUID, value: str) -> str:
    return sha256(intent.bytes + value.encode()).hexdigest()


def preview(db: Session, cfg: Settings, t: Ticket) -> Preview:
    now = utc_now()
    result = risk_review(db, cfg, t, now)
    intent = uuid4()
    expires = min(
        now + timedelta(seconds=90),
        result.as_of + timedelta(seconds=cfg.MARKET_DATA_QUOTE_MAX_AGE_SECONDS),
    )
    # Last review wins across tabs. An issued handoff cannot be superseded.
    changed = db.scalar(
        update(Guard)
        .where(Guard.slot == 1, Guard.unresolved.is_(False))
        .values(
            intent=intent,
            fingerprint=digest(intent, result.model_dump_json()),
            account_digest=digest(intent, t.account),
            expires=expires,
        )
        .returning(Guard.slot)
    )
    if not changed:
        raise ConflictError("Reconcile the outstanding handoff first.")
    db.commit()
    return Preview(intent=intent, expires=expires, review=result)


def approve(db: Session, cfg: Settings, a: Approval) -> str:
    if not a.approved or a.access != "verified":
        raise ConflictError("Confirm the exact ticket and check personal client access first.")
    now = utc_now()
    review = risk_review(db, cfg, a.ticket, now)
    if review.provider != "angel_one":
        raise ConflictError("Fixture rehearsal only. No handoff from synthetic prices.")
    expires = db.scalar(
        update(Guard)
        .where(
            Guard.slot == 1,
            Guard.intent == a.intent,
            Guard.unresolved.is_(False),
            Guard.expires > now,
            Guard.fingerprint == digest(a.intent, review.model_dump_json()),
        )
        .values(unresolved=True, fingerprint=None)
        .returning(Guard.expires)
    )
    if not expires:
        raise ConflictError("Expired, changed or already issued. Check handoff status.")
    db.commit()
    return instruction(a.intent, review, utc(expires))


def reconcile(db: Session, r: Resolution) -> State:
    if r.outcome != "not_sent" and r.access != "verified":
        raise ConflictError("Recheck access in your personal client first.")
    if not r.checked or r.outcome in {"pending", "unknown"}:
        raise ConflictError("Uncertain result. Keep locked and re-read in your personal client.")
    cleared = db.scalar(
        update(Guard)
        .where(
            Guard.slot == 1,
            Guard.intent == r.intent,
            Guard.account_digest == digest(r.intent, r.account),
            Guard.unresolved.is_(True),
        )
        .values(intent=None, account_digest=None, expires=None, unresolved=False)
        .returning(Guard.slot)
    )
    if not cleared:
        raise ConflictError("No matching unresolved intent for this account.")
    db.commit()
    return State()


def instruction(intent: UUID, review: Review, expires: datetime) -> str:
    t = review.ticket
    target = f"account_id={t.account}, symbol={t.symbol}, side={t.side}, quantity={t.quantity}"
    if t.action == "cancel":
        args = f"order_id_list=[{t.order_id}]"
    elif t.action == "close":
        args = f"symbol_list=[{t.symbol}], quantity={t.quantity}"
    else:
        args = (
            f"symbol={t.symbol}, side={t.side.lower()}, type={t.kind}, "
            f"client_order_id={intent.hex[:20]}"
            if t.action == "place"
            else f"order_id={t.order_id}"
        ) + f", quantity={t.quantity}"
        for name, value in (
            ("price", t.price),
            ("stop_loss", t.stop_loss),
            ("take_profit", t.take_profit),
        ):
            if value:
                args += f", {name}={value}"
    return (
        f"First review only. Intent {intent}. Use only https://mcp.tradingview.com/mcp. "
        "Verify OAuth, quotas and tool permissions. Read list_paper_accounts, "
        "get_paper_account_summary, search_symbols, list_paper_orders, list_paper_positions "
        "and list_paper_trades for the exact target. Never default or substitute. "
        f"Writable personal INR PAPER only: {target}, type={t.kind}, price={t.price}, "
        f"stop_loss={t.stop_loss}, take_profit={t.take_profit}. "
        f"Independent reference {review.reference} INR as of {review.as_of.isoformat()}, "
        f"tick {review.tick}, lot {review.lot}. "
        f"INR notional {review.notional}, planned loss {review.estimated_loss}, "
        f"estimated new capital at risk {review.maximum_loss}. "
        "Check available funds, holdings, existing brackets, active target, duplicate intent, "
        "lot, tick, current price and entitlement. Stop on mismatch, stale data, ambiguity, "
        "shorting, leverage, competition, challenge or broker access. "
        "Show exact final arguments and consequences including bracket cancellation. "
        "No write until I separately approve that exact call here. "
        f"Expires {expires.isoformat()}. Then at most one {review.tool} on account {t.account}: "
        f"{args}. "
        "Keep omitted fields only if they match the review. Never use bulk writes. "
        "Never retry. Re-read list_paper_orders with status=all, positions and trades. "
        "Distinguish working, pending, "
        "filled, rejected, cancelled and unknown. Display privately here only."
    )
