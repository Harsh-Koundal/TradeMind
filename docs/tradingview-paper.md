# Phase 11 · TradingView Paper Trading

## Boundary and prerequisites

TradeMind is a local review tool. Use it personally and non-commercially.
[TradingView's MCP guide](https://www.tradingview.com/mcp/docs/) describes
OAuth 2.1, plan quotas, personal clients and user-directed simulated orders.
[TradingView's terms](https://www.tradingview.com/policies/) sections 3
and 27 restrict machine use and redistribution of MCP content, including
automated decisions and execution. This implementation takes the manual
handoff route so the research platform never consumes an MCP feed or
holds a TradingView token. Availability of a documented tool does not
establish permission for a particular account.

Use a personal client with tool-by-tool approval and training disabled.
Do not use a shared workspace, auto-approval, persistent memory, chat export,
external agents or a webhook. Never paste a token, password, raw account
summary, portfolio, quote or tool response into TradeMind. Use your own
numeric target identifiers for the instruction. The application's account
selector is a session list of targets you nominate. It cannot authenticate
or verify them. TradeMind's local status does not prove a connection.

## Install and rehearse

1. Keep `EXECUTION_MODE=PAPER` and localhost bindings. No new environment
   variables are required. For local development run `.venv/bin/alembic upgrade head`
   from the configured backend directory before starting the API. For Compose,
   run `docker compose up --build -d --wait` from the root. Its backend
   applies migrations. Verify `/ready` returns 200 and the dashboard says Phase 11.
2. At [the dashboard](http://127.0.0.1:5173), select **TradingView Paper Trading**.
   For rehearsal with `MARKET_DATA_PROVIDER=fixture`, use a synthetic positive
   target ID, sync the catalog, enter an NSE equity such as `NSE:RELIANCE`
   and refresh the independent quote during a market session. Closed-session
   quotes can be stale. Enter independent planning values, including zeros
   where appropriate. Review the preview and go back. Fixture approval is blocked.
3. For a usable instruction configure the existing read-only Angel One provider
   as described in the [README](../README.md), with independently authorized
   data. Restart after provider changes and sync its instrument mappings.
   The supported subset is long-only, unleveraged NSE equities, whole lots,
   INR paper accounts and up to four price decimals. No currency conversion,
   leveraged instruments, short selling, account creation or bulk actions.

## Connect an existing paper account in your own client

1. Check current plan access and quota in the official guide. Calls consume
   quota, including reads. Do not buy access or change plans as part of setup.
   Make sure the paper account already exists. TradingView documents that
   listing accounts can initialize a main account for first-time users.
2. In a supported personal client such as ChatGPT or Codex, add a Streamable
   HTTP MCP server with exactly `https://mcp.tradingview.com/mcp`. Alternatively,
   the official Codex terminal setup is `codex mcp add tradingview --url https://mcp.tradingview.com/mcp`.
   Complete OAuth 2.1 in the browser with TradingView. Review the grant
   and allow individual tools only when needed. Never grant blanket writes.
3. Inspect the tools exposed to that session. Use the **Private portfolio**
   read request in the personal client. Check `list_paper_accounts` for the
   exact ID, name, currency and writable main or additional account.
   Competition and challenge accounts are read-only. Stop if any required
   permission, entitlement, tool or identifier is missing.
4. Select the exact target ID in TradeMind. Display balances, holdings, working
   orders and execution history privately in the client using
   `get_paper_account_summary`, `list_paper_positions`, `list_paper_orders`
   and `list_paper_trades`. Specify the account every time. Resolve
   `EXCHANGE:TICKER` with `search_symbols`. Never substitute the main account
   or a similar ticker. Mark access checked only after verifying it yourself.

## Review one instruction

| Local action | Single tool to review in the personal client |
|---|---|
| New BUY or SELL | `place_paper_order` for one market, limit or stop order. SELL reduces existing long inventory. |
| Modify | `modify_paper_order` for one active parent limit or stop order. Enter its ID and the complete desired terms. No side, instrument or order-type changes. Omitted brackets must already be absent. |
| Cancel | `cancel_paper_orders` with a single ID in `order_id_list`. Check linked brackets. |
| Close | `close_paper_positions` with one symbol and explicit quantity. Verify the long position and any bracket cancellations. |

Review prices, quantities, account, budget and loss estimates before checking
the approval box. Each new action requires a fresh review. Approval produces
private text only. Copy it once to the personal client before expiry. Do not
reuse it. Review the client's exact tool and arguments, including current
and proposed terms for edits, affected brackets, available funds, fees,
inventory, active reservations, duplicate orders and price freshness. Stop
on any mismatch or if there is insufficient quota for follow-up reads.
A separate affirmative approval of that exact single call is required
there. The documented write tools can act immediately. TradeMind cannot
enforce a third-party client's behavior, revoke copied text or prevent
manual duplicates. If the client cannot guarantee manual confirmation,
do not use its writes.

### Risk preview

Only the local, independently maintained NSE catalog and current provider
quote are queried. Budget, shares, other exposure, other position count and
loss already used are user-supplied planning constraints. Include outstanding
commitments, excluding the order being replaced. The preview cannot establish
actual account balances. The client must independently check its account.

- Virtual notional uses quantity times the specified limit or stop, or the
  latest local quote for market instructions. For BUY, planned loss uses
  quantity times entry less stop-loss per share. Without a stop, assume loss
  of the full notional. Estimated maximum new loss uses the full unleveraged
  purchase amount at the assumed price. These estimates exclude costs,
  slippage and gaps. Stop and market fills have no guaranteed price.
- The independent risk engine applies cash, lot, tick, symbol, gross and
  position limits, loss already used and the local emergency stop. The new
  planned loss plus loss used cannot exceed `PAPER_MAX_LOSS_INR`. The planned
  portfolio includes one target symbol plus other positions. Exits check
  available shares. Cancelling needs no buying power. Exits and cancellations
  add zero opening exposure but can realize losses or remove protection.
- Recheck at approval uses the same ticket, instrument increments and quote.
  A changed quote, stale source or fetch, changed ticket, replacement preview
  or expiry invalidates approval. Review lasts at most 90 seconds and never
  beyond the source quote's freshness window. Start again if time runs out.

### Outcomes and failures

Acceptance alone is insufficient. Re-read the exact account's orders with
`status=all` (the default can hide final states), trades and positions.
Match the target, IDs, quantities and any partial execution. A client tag
is a correlation aid only. An acknowledged working order remains active.
Check the resulting order after modification or cancellation and the
remaining position after closure. A rejection is not a fill. Do not send
a replacement to resolve ambiguity.

For expired OAuth, permission failure, quota exhaustion, outage or timeout,
stop. Reauthorize privately, restore access or wait for quota. After a lost
local response reload the page and select the same account. An outstanding
intent stays locked across reloads. Do not resend a write or infer failure
from an empty result. Resolve pending, partial or unknown cases with read-only
checks. Confirm a known outcome manually only after no unapproved instruction
can still run. Choose `not_sent` only when certain no write was attempted and
the old instruction has been discarded. Working, filled, rejected and
cancelled outcomes are personal attestations. TradeMind does not poll or
verify them. A new action always starts with a new review.

## Architecture and recovery

React → local FastAPI review → SQLAlchemy guard. The human transfers the
approved text to the personal client. Only that client communicates with
TradingView. No TradingView provider is registered for the OMS, backtests,
AI, forward tests or Celery. Catalog and quote controls invoke existing
market-data endpoints and never request TradingView data.

| Local endpoint under `/api/v1/paper-handoff` | Scope |
|---|---|
| GET root | External-only mode and outstanding local UUID, if any |
| POST `/preview` | Validate an independent ticket, calculate Decimal estimates and replace an unissued preview |
| POST `/approve` | Atomically consume the latest exact review and issue text once |
| POST `/reconcile` | Clear a matching guard after manual verification. No remote call |

Revision `20270102_0010` adds and seeds the single-user `handoff_guard` row.
A conditional database update serializes approvals across tabs. It stores
only local intent UUID, expiry, lock flag and intent-scoped SHA-256 digests
of the local review and target. Digests are comparison values, not encryption.
No raw ticket, provider response, account snapshot, outcome history or
OAuth token is stored in the guard. Instruction text and account selections
are transient in React. Clear clipboard copies and revoke unused client
access. Keep the database private.

Before rollback, reconcile outstanding handoffs and discard old instructions.
Stop the application before downgrading to `20270102_0009`. Downgrade removes
the guard, so never use it to bypass an uncertain outcome. The existing
paper ledger needs no conversion. Prefer a forward fix when unresolved.
