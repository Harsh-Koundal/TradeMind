# TradeMind AI live integration and validation plan

**Design only · 2 January 2027 · DISABLED**

This document grants no authority to connect, enroll, change broker permissions or trade.
TradeMind remains PAPER only. No new mode, executable adapter, credentials, environment
switch, migration, network rule or deployment is part of this deliverable.

## Scope and regulatory evidence

The proposed pilot covers one Indian retail investor running their own deterministic
strategy for their own account through Angel One SmartAPI, NSE cash equities only.
No clients, shared signals, third-party strategy hosting, derivatives, shorting,
margin funding or delegated execution. Stop for new classification and approval
if distribution, hosting, account ownership, strategy source or segment changes.
A manual click does not remove API order obligations.

This is a review of public documents, not an account-specific compliance clearance.
Before any future pilot, record the source editions, retrieval dates, amendments,
broker case reference and named reviewer. Recheck on changes and before each
pilot window. Missing or conflicting evidence keeps the affected capability disabled.

| Authority and evidence | Consequence for this design |
|---|---|
| [SEBI framework, 4 Feb 2025](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html) and [implementation timeline, para 8](https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf) | Framework applies across brokers from 1 April 2026. Broker remains responsible for API controls, order traceability and supervision. Require broker-issued unique client/app credentials and broker grievance contacts. |
| [SEBI stock broker master circular, retail API safeguards](https://www.sebi.gov.in/sebi_data/attachdocs/jun-2025/1750158789381.pdf#page=155) | Require broker-confirmed OAuth and two-factor authentication. No open or shared order API access. |
| [NSE/INVG/67858, Annexure A–C](https://nsearchives.nseindia.com/content/circulars/INVG67858.pdf) and [NSE FAQ, questions 5–11](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/FAQ_Retail%20Algo_03112025_NSE.pdf) | Self-hosted tech-savvy client uses registered client static IP. Daily API logout before the next trading day. All client API orders count as algo orders. Exchange threshold is 10 orders per calendar second per exchange. Above threshold requires registration through the broker with each relevant exchange. Below threshold still needs generic exchange tagging. |
| [NSE Client Direct API member requirements](https://www.nseindia.com/static/trade/platform-services-non-neat-decision-support-tools-algorithm-trading) | NSE points members to NSE/INVG/73992 of 30 April 2026 and updates. Obtain evidence of the broker's current permission, applicable client annexure, accepted self-hosting classification, segment and key enablement. A developer login proves none of these. |
| [Angel One April 2026 notice and FAQ](https://www.angelone.in/news/market-updates/what-s-changing-in-angel-one-s-smartapi-access-from-april-1-2026) | Confirm the self-coded exception to broker hosting. Use primary registered egress only. Reject MARKET and IOC. Angel One describes limits per exchange/segment. Apply aggregate controls even across keys and segments. |
| [SmartAPI authentication and order documentation](https://smartapi.angelone.in/docs/Orders) and [rate limits](https://smartapi.angelone.in/docs/RateLimit) | Published combined placement, modification and cancellation ceiling is 9 requests/second. Revalidate current endpoint, minute, hourly and account limits. A returned order ID does not establish execution. |

**Unresolved items block any pilot.** Obtain current written broker confirmation
of the permitted authentication grant, mapped IPs, active API version, exact
client and exchange identifiers, tag propagation, accepted product codes,
sell authorization, quotas, status semantics, trade history access, retention
obligations and outage escalation channel. Confirm any later SEBI/NSE changes
with the broker. Do not infer a right to trade at exactly 10 OPS. Registered
high-rate operation is outside scope. A strategy requiring registration or a
material change to a registered strategy must wait for applicable exchange
approval through the broker and a new review.

## Trust boundaries and permissions

| Component | Permitted capability | Prohibited capability |
|---|---|---|
| Existing FastAPI, UI, Celery, PAPER OMS, forward reports | Research and simulation as today | Live queue, credential store, broker writes, mode promotion |
| LLM, prompts, tools and ML workers | Research output only | Network route to execution, live intent creation, approvals, risk edits, secrets or broker responses |
| Separately authenticated pilot console | Select a reviewed deterministic proposal, inspect evidence, confirm, revoke or halt | Free-form broker payload, arbitrary destinations, direct broker access |
| Independent risk service | Read reconciled account and market state, reserve exposure atomically, issue one-use permit or reject | Broker write credentials or operator approval |
| Isolated execution adapter | Validate exact command against permit and confirmation, dispatch once, read broker state | Strategy inference, policy overrides, invented orders or quantity changes |
| Reconciler and auditor | Read broker and journal evidence, append observations, request halt | Submit, alter, authorize or resume orders |

Use separate processes, service identities, authenticated private transport,
database roles and deny-by-default network policies. Only the adapter can
reach approved broker transaction hosts. Restrict paths, methods, TLS origin,
response size and deadlines. Disable redirects and generic HTTP forwarding.
Where the broker bundles read/write access, keep the token solely in the
adapter and expose restricted reconciliation reads. Preserve the read-only
path guard in `backend/src/trademind/market_data/angel_one.py`. Never extend
that provider with trading verbs or copy its automatic authentication retries.
The existing localhost-only app is insufficient operator authentication.

### Enrollment and session controls

1. Default to **DISABLED** with no transaction credentials or egress. Future
   provisioning requires a separately reviewed release and explicit owner
   authorization. A feature flag, test result or forward gate cannot supply it.
2. Register a dedicated primary public static IP against the client/app via
   the broker. Verify actual NAT source using controlled network evidence
   and broker acknowledgment. Headers are insufficient. Deny dynamic IP,
   unapproved proxy, alternate address family and automatic failover.
   Angel One describes an optional secondary IP and normally one change
   per calendar week. Keep backup disabled until separately mapped, tested
   and authorized. Any IP change revokes the session.
3. Use broker-hosted interactive OAuth with 2FA, exact registered redirect,
   single-use state and PKCE where supported. Bind callback to operator,
   app, account and session. Verify account identity, exchange, entitlements
   and expiry against broker records. Public SmartAPI examples describe
   client code, PIN, TOTP and JWT. These alone do not demonstrate OAuth
   compliance. If no approved flow is evidenced, stop. Never automate PIN
   or TOTP entry, store seeds or reuse market-data tokens.
4. Hold secrets in a dedicated vault and short-lived tokens in protected
   adapter memory. Revoke and erase at logout, expiry, compromise or pilot
   end. Force daily logout before the next session. No silent refresh,
   unattended relogin or inherited authorization after restart.
5. After clean reconciliation, require a fresh operator MFA challenge and
   affirmative consent for one bounded pilot window. Record owner, masked
   account, strategy and build hashes, instrument allowlist, permitted side,
   quantity and INR ceilings, loss cap, time bounds and policy version.
   Unset limits mean zero permission. Scope expansion needs new consent.

### Command contract and two independent checks

Pilot policy permits one outstanding instruction and one new order per
authorized window. Only regular-session NSE cash delivery DAY LIMIT orders
on an approved liquid instrument are eligible. Restrict quantity to the
smallest permitted lot within the approved cap. Require available settled
inventory and broker-confirmed depository authorization for sales.
Disable modification, baskets, AMO, conditional orders and automatic exits.
Cancellation is a distinct permission for a known outstanding broker order.

1. Record immutable intent ID, account alias, exchange, segment, instrument
   token and ISIN, side, product, validity, quantity, limit, currency,
   strategy/build version, quote ID and times, and applicable algo mapping.
   Resolve these from trusted structured sources. Reject unknown fields.
2. Run a preliminary risk check. Present a separate clearly marked real-money
   preview with those fields, estimated charges, maximum committed funds,
   current holdings, remaining limits, expiry and partial-fill consequences.
   Require an affirmative, authenticated manual confirmation for **each**
   placement and cancellation. No preselection, batch approval or timeout
   acceptance. Denial or expiry leaves an audit entry and no dispatch.
3. Bind confirmation to the canonical intent digest, user, account, session,
   policy and a single-use nonce. Any change or material market movement
   invalidates it. Immediately before dispatch, independently repeat risk
   checks and reserve funds or shares under an account lock. Issue a
   short-lived authenticated permit bound to that digest and reservation.
4. The adapter verifies both proofs, current halt epoch, deadline, IP, mapping,
   session and rate budget. Atomically consume the nonce and permit and
   durably journal DISPATCHING before network I/O. Enforce a unique
   account/intent constraint and fenced single writer. Recheck halt at
   handoff. A crash across the network boundary creates uncertainty, never
   permission to resend.

Reuse the pure checks in `backend/src/trademind/domain/risk.py` only after
independent validation. Its sell path returns after checking shares. Add
symmetric live checks for both sides, including clock skew, quote and account
freshness, trading calendars, price bands, tick/lot, restricted securities,
funds, estimated costs, holdings, unsettled obligations, pending and unknown
orders, manual trades, concentration, total exposure, drawdown and daily
realized plus unrealized loss. Use exact decimals and worst-case full fills.
Reserve against concurrent requests. Broker RMS remains independently binding.
Missing data, policy, risk service or durable audit capacity denies placement.
A confirmed cancellation must identify the original account and open order
and reduce outstanding quantity only. It need not pass entry loss limits.

### Tagging and throttling

Keep a unique internal intent ID and an opaque broker-compatible correlation
tag (SmartAPI documents optional `ordertag` under 20 characters). Persist the
mapping to broker order ID, unique order ID if available, exchange order ID,
trade IDs and regulatory algo classification. The optional tag is neither
an exchange algo identifier nor an idempotency guarantee. Require evidence
that the broker applies the appropriate generic or registered exchange tag
throughout the lifecycle. Never manufacture a regulatory ID. Block unknown
mappings and halt on mismatches.

Use a shared, durable per-client budget across processes and keys. Pilot
ceiling is one write per rolling second, counting placement, modification
and cancellation together. Also enforce the stricter broker and exchange
calendar and longer-window limits, with capacity reserved for cancellations.
Disable competing API writers. Reject excess proposals locally without
queueing stale approvals. Throttling cannot trigger a write retry.

## Reconciliation and recovery

Persist local decision, transport delivery and broker status separately.
Normalize broker events to ACKNOWLEDGED, OPEN, PARTIALLY_FILLED, FILLED,
CANCEL_PENDING, CANCELLED, REJECTED, EXPIRED or UNKNOWN. Preserve raw status
codes safely. A cancellation acknowledgment is not final. An order may have
fills even when its remaining quantity is cancelled.

- On login, before dispatch, after every change, on reconnect and at close,
  compare order book, individual status, trade book, positions, holdings and
  available funds with the local ledger. Use authenticated order events as
  hints plus bounded polling within read quotas. Back off with jitter on
  transient read failures. Detect gaps, duplicates and out-of-order events.
- Match account, trading date, exchange and broker IDs. Deduplicate executions
  by scoped trade ID. Atomically post incremental quantity, price, fees and
  remaining reservation. Validate cumulative fills against ordered quantity.
  Quarantine ambiguous matches, regressions and corrections for review.
  Reconcile contract notes and actual charges against estimates when available.
- Broker executions govern actual exposure. Preserve external activity as
  separately attributed records. Never overwrite history to force a match.
  Release unfilled reservations only on confirmed terminal evidence and
  consistent trade reconciliation. Carry unresolved items across midnight.

| Failure | Required response |
|---|---|
| Timeout, malformed response, lost acknowledgment, process crash or ambiguous rejection | Mark UNKNOWN, reserve worst case, halt new entries, query authoritative records and escalate to broker if unresolved. No blind retry, replacement or automatic flattening. |
| Partial fill during cancellation | Account for all fills, verify remaining quantity and terminal status. Never assume a flat position. |
| Stale feed, stream loss, clock drift, quota breach, risk failure, account drift or unexpected trade | Latch halt, notify owner, reconcile through permitted reads and inspect broker console independently. |
| IP mismatch, expired credentials or suspected compromise | Disable writes, revoke access, use verified broker support or official console to inspect outstanding exposure, rotate compromised credentials and repeat enrollment checks. |
| Operator stop, database outage or split brain | Fence dispatch immediately. A stop cannot recall in-flight orders. Show outstanding risk and require manually confirmed cancellations through a healthy restricted path or official broker console. |

Recovery requires reconciled balances and orders, documented cause and remedy,
healthy dependencies, owner acknowledgment, fresh session consent and new
per-order confirmation. Restart always returns to DISABLED. Never replay a
previously authorized queue.

## Audit and validation gates

Record every proposal, rejection, consent, denial, expiry, policy input and
result, reservation, dispatch attempt, status transition, fill, correction,
cost, discrepancy, halt and recovery. Include UTC event and ingestion times,
IST trading day, actor, correlation IDs, code and policy versions, redacted
broker codes and verified egress identity. Use append-only, access-controlled,
encrypted storage with independently protected integrity evidence and tested
restore. Exclude tokens, PINs, TOTP, authorization headers, sensitive callback
parameters and unnecessary personal data. Restrict and audit exports.
Before provisioning, document applicable retention periods and legal holds
with the broker and compliance reviewer. Do not assume member recordkeeping
periods automatically apply to an individual.

All validation below is **planned**. Use synthetic accounts, a local fake
broker and outbound-denied environments. Never probe a production write
endpoint to test rejection.

| Gate | Exercise | Required evidence |
|---|---|---|
| Regulatory | Verify current circulars, broker permissions, OAuth, static egress, order tags, permitted products, rate windows and retention | Dated evidence register and owner review. Open questions block progression. |
| Isolation | Attempt access from LLM, PAPER worker and unauthorized operator. Start with missing settings, changed IP and expired session. | Zero broker writes and no secret disclosure. No path from Phase 10 review to dispatch. |
| Authorization | Simulate denial, stale preview, altered quantity, replayed nonce, concurrent approvals and revocation during handoff. | Zero unauthorized dispatches and at most one simulated dispatch per approved intent. |
| Risk and mapping | Test both sides at and beyond limits, stale quotes, insufficient inventory, unknown tags, wrong segments, tick errors and quota boundaries. | Expected rejection codes, exact decimal reservations and broker fixture mapping. |
| Fault injection | Drop acknowledgment after fake acceptance, crash before and after send, reorder events, race cancellation and fills, lose storage and restart. | No duplicate order or fill. Uncertainty blocks resumption. Ledger matches independent broker fixtures after recovery. |
| Operations | Rehearse stop, broker-console escalation, restore, session rollover, contract-note reconciliation and audit export. | Complete redacted timeline, reconciled cash and holdings, named incident owner and measured recovery times. |
| Independent review | Review evidence and any broker-provided non-production certification results. Verify sandbox isolation before any separately authorized connectivity. | Signed findings and zero unresolved safety defects. Absence of a verified sandbox does not justify a production test. |

**Future pilot decision only.** Passing these gates produces a review packet.
It never enables execution. Any future implementation and live test require
separate authorization and change review. The owner must attend throughout,
confirm every instruction, monitor broker state independently and close the
window after one order or any anomaly. Preserve the disabled state until a
new explicit decision. Unattended trading is outside this specification.
