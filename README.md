# TradeMind AI

Locally hosted, single-user algorithmic stock research and paper trading platform.

> **Phase 11 — TradingView personal paper review and handoff**
> All balances and transactions are strictly simulated (`PAPER` mode). Broker access remains read-only.

---

## Phase 11 · TradingView Paper Trading

Open **TradingView Paper Trading** beside **System status**. This is a personal
review and handoff page. OAuth, portfolio display, tool checks, final confirmation
and order reconciliation happen in a separate personal MCP client. TradeMind
has no TradingView connection or execution endpoint. The internal simulator
and Angel One read-only feed remain separate.

See [Phase 11 setup, safeguards and troubleshooting](docs/tradingview-paper.md)
before use. No TradingView secrets belong in this project. Default fixture
prices permit rehearsal only. Migration `20270102_0010` adds one local review
guard. Keep the app single-user and on localhost.

## Architecture

```text
TradeMind/
├── docker-compose.yaml        # Docker Compose stack with PostgreSQL, Redis, API, workers and UI
├── .env.example               # Documented environment variables (no real secrets)
├── backend/                   # Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic + Pytest
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/
│   │       └── 20270101_0001_initial_phase0_schema.py
│   ├── src/trademind/
│   │   ├── asgi.py            # ASGI entrypoint (`trademind.asgi:app`)
│   │   ├── main.py            # FastAPI app factory, middleware, security headers
│   │   ├── ai/                # Research contracts, providers, cache and cost controls
│   │   ├── core/              # Env validation, structured JSON logging, error handling
│   │   ├── domain/            # ExecutionMode (PAPER only), Decimal Money/Quantity, models
│   │   ├── market_data/       # Provider ABC, fixture, Angel One (read-only), NSE calendar, validation, retries
│   │   ├── db/                # SQLAlchemy Base, ORM models, engine & migration probes
│   │   ├── services/          # Health, readiness, system info, market-data ingestion services
│   │   └── api/               # Versioned routers & dependencies
│   └── tests/                 # Automated Pytest suite
├── frontend/                  # React 19 + TypeScript + Tailwind CSS v4 + Vite + Vitest
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── src/
│       ├── api/               # Typed client for /health, /ready, /api/v1/system/info
│       ├── components/        # StatusBadge, StatusCard, ErrorBanner
│       ├── types/             # TypeScript API contracts
│       ├── test/              # Vitest + Testing Library tests
│       └── App.tsx
```

---

## Safety & Security Defaults (Phase 0)

- **PAPER mode only** enforced at four layers:
  1. `ExecutionMode` enum contains only `PAPER`.
  2. Pydantic `Settings` and domain models reject any other mode at startup/validation.
  3. PostgreSQL `CHECK (execution_mode = 'PAPER')` constraints on `paper_accounts` and `paper_orders`.
  4. `docker-compose.yaml` pins `EXECUTION_MODE: PAPER` and the UI displays a `Paper Mode Only` badge.
- **Exact `Decimal` financial arithmetic**: monetary values (`Numeric(18, 4)`) and quantities (`Numeric(18, 6)`) strictly reject `float`, `bool`, `NaN`, and `Infinity`. JSON responses serialize decimals as strings to preserve exact precision.
- **Localhost-only by default**:
  - Backend refuses non-loopback `HOST` values unless `ALLOW_NON_LOCALHOST_BIND=true` is explicitly set (used inside the container where Compose still publishes strictly to `127.0.0.1`).
  - Frontend Vite dev/preview server binds strictly to `127.0.0.1:5173`.
  - Docker Compose publishes **all** host ports strictly to `127.0.0.1`:
    - Frontend: `http://127.0.0.1:5173`
    - Backend API: `http://127.0.0.1:8000` (docs: `http://127.0.0.1:8000/docs`)
    - PostgreSQL: `127.0.0.1:5432`
- **No wildcard CORS**, secret redaction in structured JSON logs, correlation `X-Request-ID` header, security response headers, and non-root Docker images.

---

## Prerequisites

- **Docker Compose mode**: Docker Engine + Docker Compose v2+
- **Local dev mode (optional)**: Python 3.12+ (with `uv`), Node.js 22+, PostgreSQL 16+

---

## Quick Start (Docker Compose)

1. Create your local `.env` file and set a strong URL-safe password:

```bash
cp .env.example .env
# Generate a local password and replace `replace_with_local_postgres_password` in .env:
openssl rand -hex 24
```

2. Build and start all six services (`postgres`, `redis`, `backend`, `celery-worker`, `celery-beat`, `frontend`). Keep automation disabled for fixture testing.

```bash
docker compose up --build -d --wait
```

3. Verify services and health endpoints:

```bash
docker compose ps
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
curl http://127.0.0.1:8000/api/v1/system/info
```

Check that all six services are healthy, `/ready` returns HTTP 200 with migrations at head, and system info reports Phase 11 in PAPER mode. The backend image uses `/app/src` for both Alembic and application imports. Rebuild all backend services together after dependency changes.

4. Open the frontend at `http://127.0.0.1:5173`.

5. Stop services (data persists in the `postgres_data` volume):

```bash
docker compose down
```

---

## Local Development (Without Full Compose)

### Start PostgreSQL only

```bash
docker compose up -d postgres
```

### Backend

```bash
cd backend
uv venv --python 3.12
uv pip install -e ".[dev]"

# Ensure DATABASE_URL points to your local PostgreSQL instance (see ../.env.example)
set -a && source ../.env && set +a
.venv/bin/alembic upgrade head
.venv/bin/uvicorn trademind.asgi:app --host 127.0.0.1 --port 8000 --reload
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Vite binds to `http://127.0.0.1:5173` and proxies `/health`, `/ready`, and `/api` to `http://127.0.0.1:8000` (override with `VITE_API_PROXY_TARGET`).

---

## System and market data endpoints

| Method | Path | Purpose | Status Codes |
| --- | --- | --- | --- |
| `GET` | `/health` | Liveness probe (no DB dependency) | `200` |
| `GET` | `/ready` | Readiness probe (DB `SELECT 1` + Alembic head check) | `200`, `503` |
| `GET` | `/api/v1/system/info` | Non-sensitive platform metadata & capability flags | `200` |
| `GET` | `/api/v1/market-data/status` | Active provider metadata, NSE session state & DB row counts | `200` |
| `GET` | `/api/v1/market-data/calendar` | NSE market session status (`?at=ISO8601`) & upcoming holidays | `200` |
| `POST` | `/api/v1/market-data/instruments/sync` | Discover instruments & upsert canonical symbol/token mappings | `200` |
| `GET` | `/api/v1/market-data/instruments` | Search/list paginated instruments with active provider mappings | `200` |
| `GET` | `/api/v1/market-data/instruments/{symbol}/mapping` | Lookup canonical instrument & all provider token mappings | `200`, `404` |
| `POST` | `/api/v1/market-data/candles/sync` | Fetch, validate, deduplicate & upsert historical OHLCV candles | `200`, `404`, `422` |
| `GET` | `/api/v1/market-data/candles` | Query canonical OHLCV candles with freshness evaluation | `200`, `404` |
| `POST` | `/api/v1/market-data/quotes/refresh` | Fetch quotes, validate, compute freshness & persist snapshots | `200`, `404`, `422` |
| `GET` | `/api/v1/market-data/quotes` | Latest stored quotes with recomputed market-aware freshness | `200` |
| `GET` | `/api/v1/market-data/freshness` | Freshness report across tracked instruments | `200` |
| `GET` | `/api/v1/market-data/sync-runs` | Bounded ingestion audit log | `200` |

All errors return a consistent envelope with `X-Request-ID` and never leak stack traces:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Not Found",
    "request_id": "...",
    "details": null
  }
}
```

---

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `APP_NAME` | No | `TradeMind AI` | Display name for API/OpenAPI metadata |
| `APP_ENV` | No | `development` | One of `development`, `test`, `production` |
| `APP_VERSION` | No | `0.1.0` | Application version string |
| `EXECUTION_MODE` | No | `PAPER` | Strictly `PAPER`; any other value fails startup |
| `HOST` | No | `127.0.0.1` | Bind host; must be loopback unless `ALLOW_NON_LOCALHOST_BIND=true` |
| `PORT` | No | `8000` | Backend HTTP port (`1..65535`) |
| `ALLOW_NON_LOCALHOST_BIND` | No | `false` | Explicit container opt-in for `0.0.0.0` behind localhost port mapping |
| `CORS_ORIGINS` | No | `http://127.0.0.1:5173,http://localhost:5173` | Comma-separated or JSON list; `*` is rejected |
| `LOG_LEVEL` | No | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |
| `LOG_FORMAT` | No | `json` | `json` or `console` |
| `DEFAULT_BASE_CURRENCY` | No | `USD` | `USD`, `INR`, `EUR`, or `GBP` |
| `DATABASE_URL` | **Yes** | — | PostgreSQL DSN (`postgresql+psycopg://...`); SQLite allowed only in `APP_ENV=test` |
| `POSTGRES_DB` | Compose | `trademind` | PostgreSQL database name |
| `POSTGRES_USER` | Compose | `trademind` | PostgreSQL username |
| `POSTGRES_PASSWORD` | Compose | — | Required local PostgreSQL password (use URL-safe chars, e.g. `openssl rand -hex 24`) |
| `POSTGRES_PORT` | Compose | `5432` | Host port bound to `127.0.0.1` |
| `BACKEND_PORT` | Compose | `8000` | Host port bound to `127.0.0.1` |
| `FRONTEND_PORT` | Compose | `5173` | Host port bound to `127.0.0.1` |
| `DB_POOL_SIZE` | No | `5` | SQLAlchemy connection pool size |
| `DB_MAX_OVERFLOW` | No | `10` | SQLAlchemy overflow connections |
| `DB_POOL_TIMEOUT_SECONDS` | No | `10` | Pool checkout timeout |
| `DB_CONNECT_TIMEOUT_SECONDS` | No | `5` | PostgreSQL connect timeout |
| `VITE_API_PROXY_TARGET` | No | `http://127.0.0.1:8000` | Vite dev server proxy target |
| `MARKET_DATA_PROVIDER` | No | `fixture` | `fixture` (offline synthetic test data) or `angel_one` (read-only) |
| `MARKET_DATA_DEFAULT_EXCHANGE` | No | `NSE` | Default exchange for discovery/queries |
| `MARKET_DATA_QUOTE_MAX_AGE_SECONDS` | No | `120` | Live-session quote staleness threshold |
| `MARKET_DATA_DAILY_CANDLE_MAX_AGE_DAYS` | No | `4` | Closed-market daily candle buffer |
| `MARKET_DATA_INTRADAY_CANDLE_MAX_AGE_SECONDS` | No | `900` | Live-session intraday bar staleness threshold |
| `MARKET_DATA_REQUEST_TIMEOUT_SECONDS` | No | `10` | HTTP timeout for broker market-data requests |
| `MARKET_DATA_MAX_RETRIES` | No | `3` | Bounded retry count for transient/rate-limit errors |
| `NSE_HOLIDAYS_FILE` | No | — | Optional JSON file overriding/extending official NSE holidays |
| `ANGELONE_API_KEY` | If `angel_one` | — | SmartAPI key (`SecretStr`, never logged) |
| `ANGELONE_CLIENT_CODE` | If `angel_one` | — | Angel One client ID |
| `ANGELONE_PIN` | If `angel_one` | — | Angel One 4-digit trading PIN (`SecretStr`, never logged) |
| `ANGELONE_TOTP_SECRET` | If `angel_one` | — | Base32 TOTP secret for `pyotp` (`SecretStr`, never logged) |
| `ANGELONE_BASE_URL` | No | `https://apiconnect.angelone.in` | Allowlisted official HTTPS SmartAPI base URL |
| `ANGELONE_SCRIP_MASTER_URL` | No | `https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json` | Official daily instrument master JSON URL |
| `ANGELONE_HISTORICAL_RPS` | No | `2.5` | Rate limit for `getCandleData` (capped at `3.0` rps) |
| `ANGELONE_QUOTE_RPS` | No | `1.0` | Rate limit for `market/v1/quote/` (capped at `1.0` rps) |
| `ANGELONE_MAX_QUOTE_BATCH_SIZE` | No | `50` | Symbols per bulk quote call (capped at `50`) |

---

## Market-Data Providers & Official References

- **Fixture provider (`fixture`, default)**: Offline, deterministic synthetic series for NSE symbols (`RELIANCE`, `TCS`, `INFY`, `HDFCBANK`, `ICICIBANK`, `SBIN`, `NIFTYBEES`). Marked clearly as synthetic test data — never claims to be live prices.
- **Angel One SmartAPI (`angel_one`, strictly read-only)**:
  - Auth: `POST /rest/auth/angelbroking/user/v1/loginByPassword` (TOTP via `pyotp`), `generateTokens`, `logout`
  - Instruments: `GET https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json` (handles `NSE` / `nse_cm` cash equity `-EQ` records; converts `tick_size` from paise to rupees)
  - Historical OHLCV: `POST /rest/secure/angelbroking/historical/v1/getCandleData` (auto-chunked per official max-day window: 30d `1m`, 60d `3m`, 100d `5m`/`10m`, 200d `15m`/`30m`, 400d `1h`, 2000d `1d`; max 3 rps)
  - Quotes: `POST /rest/secure/angelbroking/market/v1/quote/` (`mode: "FULL"`, up to 50 symbols/call, max 1 rps)
  - **Order endpoints are unconditionally blocked** by an explicit allowlist/blocklist (`ReadOnlyViolationError`), including `/order/v1/getLtpData`.
  - JSON numeric floats are parsed directly into exact `Decimal` (`parse_float=Decimal`).
  - Redirects disabled, HTTPS official host allowlists enforced, response sizes bounded (`10 MiB` API / `64 MiB` scrip master).
- **NSE market calendar**: Official weekday trading holidays loaded from circulars `NSE/CMTR/71775` (2026) and `NSE/CMTR/78111` (2027), continuous session `09:15–15:30 IST` (`Asia/Kolkata`). Extend/override via `NSE_HOLIDAYS_FILE`.

### Quick Market-Data Smoke Flow (Fixture Mode)

```bash
curl -X POST http://127.0.0.1:8000/api/v1/market-data/instruments/sync -H "Content-Type: application/json" -d '{"exchange":"NSE"}'
curl -X POST http://127.0.0.1:8000/api/v1/market-data/candles/sync -H "Content-Type: application/json" -d '{"symbol":"RELIANCE","exchange":"NSE","interval":"ONE_DAY","start":"2026-12-01T00:00:00Z","end":"2027-01-01T18:00:00Z"}'
curl "http://127.0.0.1:8000/api/v1/market-data/candles?symbol=RELIANCE&interval=ONE_DAY"
curl -X POST http://127.0.0.1:8000/api/v1/market-data/quotes/refresh -H "Content-Type: application/json" -d '{"symbols":["RELIANCE","TCS"],"exchange":"NSE"}'
curl http://127.0.0.1:8000/api/v1/market-data/freshness
```

---

## Database Migrations

```bash
cd backend
# Apply migrations
.venv/bin/alembic upgrade head
# Only on a disposable database, as this removes the AI budget history
.venv/bin/alembic downgrade -1
# Check current revision
.venv/bin/alembic current
```

Database tables (all monetary columns fixed-precision `Numeric(18, 4)`, quantities `Numeric(18, 6)`):
- Phase 0: `instruments`, `paper_accounts`, `paper_positions`, `paper_orders`, `paper_fills`
- Phase 1 (`20270101_0002`): `instrument_provider_mappings`, `ohlcv_candles`, `market_quotes`, `market_data_sync_runs`
- Phase 2 (`20270101_0003`): `signal_candidates`
- Phase 3 (`20270101_0004`): `portfolio_ledger`, reservation and accounting columns on paper accounts and positions
- Phase 4 (`20270101_0005`): order tracking, fill references, fees and kill switch
- Phase 5 (`20270101_0006`): `backtest_runs` and separate transaction tax in `portfolio_ledger`
- Phase 6 (`20270101_0007`): `ai_usage` for persistent daily cost reservations

## Virtual INR portfolio

Back up the database and run the upgrade above before starting the new backend.
The migration takes table locks and backfills existing position costs from average cost and quantity.
Verify the revision with `alembic current` and check the portfolio endpoint.
After any postings, prefer a forward fix or restore a consistent backup. Downgrading below Phase 3
drops the ledger and reservations while leaving the cash and share balances in place.

Optional `PORTFOLIO_STARTING_CAPITAL=200` sets the positive INR opening balance
for the dedicated local PAPER account. The first successful portfolio or order request
creates it once with an OPEN entry. Changing the setting later has no effect.
Keep the single-user API on localhost. Broker balances and broker order submission are excluded.

| Method | Path | Result |
|---|---|---|
| GET | `/api/v1/portfolio` | Cash, open positions, P&L and equity |
| GET | `/api/v1/portfolio/ledger?after=0&limit=50` | Immutable signed changes in ascending sequence order. Pass the last sequence as the next cursor. Maximum 200 entries. |
| POST | `/api/v1/portfolio/transactions` | Record one virtual movement and return its ledger entry (201) |

Example request body for a cash reservation

```json
{"request_id":"70442c12-9754-423a-b5c7-7745af100020","kind":"RESERVE_CASH","amount":"50.00"}
```

Use a unique UUID per movement. Duplicate IDs and insufficient balances return 409.
Send positive decimal strings or integers. Money uses four decimals and shares six,
rounded half-even. Use active INR instrument IDs from `GET /api/v1/market-data/instruments`.

- `RESERVE_CASH` and `RELEASE_CASH` take `amount`.
- `RESERVE_SHARES` and `RELEASE_SHARES` take `instrument_id` and `quantity`.
- `BUY` and `SELL` also require a manual virtual unit `price`. They consume available
  balances by default. Set `from_reserved` to true to use only reserved cash for
  a purchase or reserved shares for a sale. Reservations are pooled per account
  for cash and per instrument for shares. Manual entries have no fees or taxes.

Sales realize proceeds less proportional weighted-average cost, allocating the
remaining basis on full exit. Equity equals available plus reserved cash plus
the value of all shares, including reserved shares. Unrealized P&L is that share
value less remaining cost. Valuation uses the configured provider's latest stored
quote, which may be stale or synthetic. Check `quote_fetched_at`. A missing quote
has a null price and timestamp and uses cost basis for valuation.

---

## Phase 4 paper orders

Paper orders require at least `20270101_0005`. The migration takes table locks
and adds indexes on orders and fills. Existing orders without an expiry remain outside
the OMS. Verify `GET /api/v1/orders` and `GET /api/v1/orders/kill-switch` after upgrade.
Before rolling back, stop submissions, cancel all active orders and back up the database.
Downgrading discards event cursors, fee attribution, the emergency stop and reservation
ownership. Prefer a forward fix after trading.

Keep the API on localhost. The OMS only reads stored quotes and instrument mappings.
Sync instruments and refresh quotes through the existing market data API. Submit a
paper order with a fresh quote, refresh quotes again, then call `POST /api/v1/orders/process`.
Manual processing works with automation disabled. No provider credentials are needed for fixture data.
Closed-session fixture quotes can be too old to trade.

| Method | Route under `/api/v1/orders` | Behavior |
|---|---|---|
| POST | root | Validate and reserve funds or shares. Returns 201. |
| GET | root or `/{id}` | List orders or inspect one order. |
| GET | `/{id}/fills` | List simulated fills, quote IDs, prices and commissions. |
| POST | `/process` | Advance each active order by at most one fresh event. |
| POST | `/{id}/cancel` | Release only the outstanding reservation. |
| GET, PUT | `/kill-switch` | Read or set persistent state with `{"enabled":true}` or `{"enabled":false}`. |

Example limit order body, replacing the instrument UUID with one from the local catalog

```json
{
  "client_order_id": "demo-001",
  "instrument_id": "58736973-483e-48c8-a66a-cdf249d5a3f3",
  "side": "BUY",
  "order_type": "LIMIT",
  "quantity": "2",
  "limit_price": "25.00"
}
```

Use BUY or SELL, whole lots and exact price ticks. Omit `limit_price` for MARKET.
Optional `expires_at` takes a timezone-aware timestamp and defaults to 24 hours
after acceptance. Each successful OMS request expires overdue orders before other
work. Expiry takes priority over queued quotes. The API reports EXPIRED for a
cancellation with reason EXPIRED. Lists accept `limit` (1–200, default 50) and
`offset` (default 0). At most 200 orders can be active. Duplicate client IDs
and risk violations return 409 without creating a new order.

The switch cancels all outstanding orders atomically, releases their reservations
and blocks new orders, fills and manual trades. Resetting it leaves cancellations
in place. Phase 3 manual entries are accounting adjustments outside order risk
and pricing rules. They cannot consume or release an order's reservations.

### Simulation settings

These optional backend settings are passed through Compose. Restart the backend
for changes to apply. Active orders are checked against current settings at fill time.

| Variable | Default | Use |
|---|---:|---|
| `PAPER_MAX_EXPOSURE_INR` | 100000 | Gross marked holdings plus outstanding buy commitments |
| `PAPER_MAX_SYMBOL_INR` | 25000 | Same limit per instrument |
| `PAPER_MAX_LOSS_INR` | 1000 | Block buys when cumulative realized plus unrealized P&L reaches this loss |
| `PAPER_MAX_POSITIONS` | 10 | Distinct holdings and pending buy instruments |
| `PAPER_FEE_BPS` | 0 | Commission per lot, rounded half-even to four INR decimals |
| `PAPER_SPREAD_BPS` | 0 | Full synthetic bid/ask spread |
| `PAPER_SLIPPAGE_BPS` | 0 | Additional adverse price movement per side |
| `PAPER_LOTS_PER_EVENT` | 1 | Maximum simulated lots per order per distinct event |
| `MARKET_DATA_QUOTE_MAX_AGE_SECONDS` | 120 | Strict age ceiling for both source and fetch timestamps |

The INR limits are absolute. Set them below the starting capital to make them
binding on a small portfolio. Sales that reduce exposure remain possible at the
loss limit. The simulator adds half the spread plus slippage for buys and subtracts
it for sells, rounding to the next adverse tick. A basis point is 0.01%.
Buy reservations use the limit or current simulated market price plus fees.
Price gaps can use additional free cash. Failed fill-time checks cancel the
remainder. Buy fees increase basis and sell fees reduce proceeds.

The cursor starts at acceptance. Each step considers the earliest subsequent
fresh source timestamp, falling back to fetch time when absent. The quote must
also have been fetched after acceptance. Flagged stale and future quotes are
ineligible. Repeated timestamps cannot fill an order twice. An unmarketable limit
advances the cursor without filling. Call process again to advance queued events.
The lot cap models liquidity independently per order. Quote volume is not used.
Order, fill, reservations, positions and ledger changes commit together.

## Phase 5 historical replay

Back up the database and upgrade to `20270101_0006` before starting the backend.
Adding the nonnegative tax column takes a ledger table lock. Existing entries
default to zero tax. Verify `alembic current` and `GET /api/v1/backtests`. A
downgrade removes reports and tax attribution but leaves the isolated paper
accounts and journals. Prefer a forward fix or restore a consistent backup.

Sync the instrument catalog and import historical candles from the configured
provider first. Replay uses only local data. One synchronous request covers a
single INR instrument and 2–500 completed bars. The optional NIFTYBEES series
for relative strength has the same bound. Use timezone-aware timestamps.

| Method | Endpoint | Result |
|---|---|---|
| POST | `/api/v1/backtests` | Create and save a complete report (201) |
| GET | `/api/v1/backtests?limit=20&offset=0` | List recent runs |
| GET | `/api/v1/backtests/{id}` | Read inputs, equity curves, fills, rejection reasons and comparisons |
| POST | `/api/v1/backtests/{id}/replay` | Create a new run with the saved inputs (201) |
| GET | `/api/v1/backtests/{id}/ledger/{portfolio}?limit=50&after=0` | Read immutable entries by strategy ID, `cash_only` or `buy_and_hold` |

Example request with explicit simulation assumptions

```json
{
  "symbol": "NIFTYBEES",
  "exchange": "NSE",
  "interval": "ONE_DAY",
  "start": "2026-01-01T00:00:00+05:30",
  "end": "2026-12-31T23:59:59+05:30",
  "starting_capital": "10000",
  "lots": 1,
  "strategies": {
    "momentum_roc_rsi_volume": {"momentum_period": 10},
    "trend_following_ema_macd": {}
  },
  "costs": {
    "fee_bps": 1,
    "buy_tax_bps": 1,
    "sell_tax_bps": 1,
    "spread_bps": 2,
    "slippage_bps": 1
  }
}
```

Omit `strategies` to evaluate all registered strategies with their defaults.
Capital defaults to `PORTFOLIO_STARTING_CAPITAL`. Each strategy and benchmark
starts with its own cash, account, position and ledger. All are saved together
or rolled back together. The operational portfolio, quotes, orders and kill
switch remain independent.

### Timing and execution assumptions

- The simulated clock moves from open to close. Only bars fully inside the
  window and completed by capture time are included. Daily NSE labels at
  midnight IST are mapped to the standard 09:15–15:30 session. Other timestamps
  are used as stored. Both series share one capture cutoff. Replay rejects
  overlapping candles, invalid price ranges and durations inconsistent with
  the declared interval.
- Indicators warm up inside the requested window. At each close, strategies
  receive only completed price and reference bars. An active signal can trade
  once at the next recorded open if still valid. No same-bar executions or
  forced exits at the end. Inspect missing sessions and corporate actions in
  the source data. Replay cannot recover historical revisions or missing bars.
- Long-only, one fixed-size position. BUY enters when flat and SELL exits fully.
  Size defaults to one lot and cannot exceed `PAPER_LOTS_PER_EVENT`. The
  instrument's catalog lot and tick sizes at capture are held fixed throughout.
  The Phase 4 risk engine checks cash, shares, sizing, exposure and loss limits.
- Costs above are the per-request defaults. All five rates are illustrative
  integer basis points (0–1000). They are simulation assumptions, with no
  claim to represent statutory rates or an actual brokerage tariff. One basis
  point is 0.01%. Half the spread plus slippage moves the open adversely before
  tick rounding. Commission applies per lot and side-specific transaction tax
  applies to executed notional. Both round half-even to four INR decimals.
  Buy charges increase basis and sell charges reduce proceeds.
- A candidate price and quantity are fixed at the open. At close, the engine
  rejects fills outside the observed range or above total bar volume. It never
  clips prices to favorable extremes. Fill times record the open and ledger
  timestamps record confirmation at close. This is an OHLCV approximation
  without order-book depth or intrabar sequencing.

### Metrics and reproducibility

Cash earns zero interest. Buy-and-hold attempts the same lot size at the first
open under identical execution and cost assumptions and holds until the final
mark. If the purchase fails, the benchmark stays in cash and records the reason.
Equity includes open positions marked to the close without hypothetical exit
fees. Excess returns are differences in percentage points against each benchmark.

Net return is the percentage change from opening capital. Maximum drawdown is
the largest percentage fall from the running peak, including initial capital.
Turnover is gross buy plus sell notional divided by initial capital, expressed
as a percentage. Win rate counts positive closed trades over all closed trades.
Average profit and signed average loss use their respective subsets. Expectancy
is mean net realized INR per closed trade, including breakevens. Empty samples
return null.

The report freezes candles, reference data, strategy parameters and versions,
risk limits, instrument rules and costs. A SHA-256 fingerprint identifies those
inputs. Replays verify the fingerprint and versions, reuse the saved data and
allocate fresh account and run IDs. Numeric results are decimal strings.

## Phase 6 advisory AI research

Back up the database and run `cd backend && .venv/bin/alembic upgrade head`
before starting the updated backend. Verify revision `20270101_0007` and
`GET /ready`. This creates one budget row per UTC day when a paid request is
admitted. To disable inference, switch to `mock` and restart. Downgrading
removes budget history, so leave paid calls disabled until the next UTC day
or restore the counters from a consistent backup.

### Try it offline

Sync an INR instrument, import recent candles for its configured provider and
refresh quotes. Send a request to `POST /api/v1/research/ai` with a positive
quantity in shares. Use a registered strategy ID from `GET /api/v1/research/strategies`.

```json
{
  "symbol": "INFY",
  "exchange": "NSE",
  "interval": "FIVE_MINUTE",
  "strategy_id": "momentum_roc_rsi_volume",
  "quantity": "1"
}
```

The default mock returns HOLD without a network request. The response includes
the timestamped snapshot, strategy action, version and configuration hash,
provider and model, prompt and policy versions, cache status, risk result and
final advisory action. The assessment can be null when the model is unavailable,
the reply fails validation or there is insufficient active history. Invalid
request bodies return 422. Unknown instruments and strategies return 404.

### Provider setup

These backend settings are passed through Compose. Restart the backend after
changes. Keep the API local to a trusted single user. Only enable hosted
inference when authorized to transmit the technical indicators and evidence.

| Variable | Default | Purpose |
|---|---|---|
| `AI_PROVIDER` | `mock` | Optional selection of `mock`, `ollama` or `openai` |
| `AI_MODEL` | empty | Required for inference. Choose an exact versioned tag or dated model ID |
| `AI_EVIDENCE_FILE` | empty | Optional backend path to a trusted JSON file, e.g. `/data/research.json` |
| `AI_TIMEOUT_SECONDS` | `15` | Optional provider deadline and separate cache-lock wait limit, 1–90 seconds |
| `AI_CACHE_SECONDS` | `60` | Optional process-local assessment lifetime, 0–300 seconds. Zero disables caching |
| `OPENAI_API_KEY` | empty | Required for OpenAI only. Inject a backend secret at runtime |
| `AI_DAILY_BUDGET_USD` | `0` | Shared daily USD reservation cap. Zero disables paid requests |
| `AI_MAX_USD_PER_MILLION_TOKENS` | `0` | Required for OpenAI. Set to an upper bound on both input and output rates. Zero disables paid requests |

**Ollama** — Install a local model with [structured output support](https://docs.ollama.com/capabilities/structured-outputs),
assign a unique version tag such as `research:v1`, and set `AI_PROVIDER=ollama`
and `AI_MODEL=research:v1`. Use a local-only server at
`http://127.0.0.1:11434/api/chat`. The backend must share its network namespace.
For a host Ollama instance, run the backend on the host. Container loopback
belongs to the container. Avoid repointing version tags. Cloud and latest tags
are rejected.

**OpenAI** — Set `AI_PROVIDER=openai`, supply the key and a dated model ID
supporting [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
in Chat Completions, and set both budget variables. Check the selected model's
[pricing](https://openai.com/api/pricing/) before enabling it. Calls use the fixed
OpenAI HTTPS endpoint with storage disabled. Each attempt reserves 37,632 tokens
at the configured upper rate, rounded up to whole micro-USD. This covers up to
32,768 input bytes, 4,096 tokens of framing allowance and 768 completion tokens.
Reservations are atomic across workers and survive restarts. Failed calls retain
their reservation. This is an application estimate dependent on configured rates.
Keep separate provider-side spending controls in place.

### Authorized publications

The operator supplies published material. The application does not scrape news
or accept source permissions in the API request. Mount the file read-only in
the backend if using Compose. Below is a synthetic example of the file format.

```json
[
  {
    "id": "demo-filing-01",
    "symbol": "DEMO",
    "exchange": "NSE",
    "kind": "disclosure",
    "source": "issuer",
    "published_at": "2026-12-01T09:00:00+05:30",
    "text": "The issuer published its quarterly report.",
    "allowed_providers": ["mock", "ollama"]
  }
]
```

Use `fundamental`, `news` or `disclosure`. Include units and reporting periods
in fundamental summaries. Provide unique IDs, timezone-aware publication times
and explicit permissions for each provider. Only include material whose provenance
and redistribution rights you verified. Never put secrets or personal data here.
The file is limited to 1 MiB and 1,000 rows. At most five published items per
category enter the snapshot. Omitting the file leaves those categories empty.
Invalid files and suspicious text cause HOLD. Text filtering is a precaution.
The model cannot invoke tools, browse, access the database or submit orders.

### Decision and safety rules

`research-v1` separates system instructions from untrusted JSON evidence.
Providers receive a bounded snapshot with completed technical data, timestamps
and approved publications. Brokerage settings, portfolio state, quantity and
execution interfaces stay outside the prompt. The HTTP adapters reject redirects,
unexpected model versions, incomplete responses and tool calls.

Strict Pydantic validation requires BUY, SELL or HOLD, one to five plain-text
reasons, unique evidence IDs present in this snapshot, numeric uncertainty in
[0, 1] and a future expiration within 15 minutes of snapshot time. Directional
assessments must cite `technical`. Invalid or unavailable replies yield HOLD.

`agreement-v1` requires an active deterministic strategy, matching direction
and uncertainty at most 0.30. The earlier expiration controls. Every qualifying
proposal passes through the same independent risk checks as a paper market
order, including the kill switch, quote freshness, exposure, available funds
and ownership. The preview rolls back and never submits an order. Failure yields
HOLD. Up to 128 validated assessments are cached per process by model, provider,
prompt version and evidence content, including source timestamps. Expired entries
are never used and risk checks run again on cache hits.

## Phase 8 — Automation, Redis & Celery Workers

API, Celery workers, and Celery Beat all run from the **same backend codebase and Docker image** (`backend/Dockerfile`). Scheduling uses the exchange calendar (`NSEMarketCalendar`) in **`Asia/Kolkata` (IST)**.

### Services (`docker-compose.yaml`)

- `postgres` (`127.0.0.1:5432`) — durable database state & migrations
- `redis` (`127.0.0.1:6379`) — AOF-persisted Celery broker, result backend, distributed job locks, and TTL heartbeats
- `backend` (`127.0.0.1:8000`) — FastAPI API (runs `alembic upgrade head` on startup)
- `celery-worker` — executes queued tasks across `celery`, `market_data`, `strategy`, `monitor`, `maintenance` queues with `task_acks_late=True`, `task_reject_on_worker_lost=True`, and bounded retries
- `celery-beat` — emits market-aware periodic jobs in `Asia/Kolkata` timezone (pre-open sync, market-data refresh, strategy cycle, independent order/position monitor, daily report, restart recovery, heartbeats)
- `frontend` (`127.0.0.1:5173`) — React UI (engine continues operating when the browser is closed)

### Local Worker Commands (Outside Docker)

```bash
cd backend
set -a && source ../.env && set +a

# Start Redis only (or use local redis-server)
docker compose up -d redis

# Worker (same codebase)
.venv/bin/celery -A trademind.automation.celery_app:celery_app worker --loglevel=info \
  --queues=celery,market_data,strategy,monitor,maintenance --concurrency=2

# Beat scheduler (Asia/Kolkata)
.venv/bin/celery -A trademind.automation.celery_app:celery_app beat --loglevel=info \
  --schedule=/tmp/celerybeat-schedule
```

### Automation API Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/automation/status` | Unified state, kill switch, Redis health, NSE session (IST), heartbeats & recent jobs |
| `POST` | `/api/v1/automation/pause` | Pause automated market-data and strategy cycles |
| `POST` | `/api/v1/automation/resume` | Resume scheduling (requires `{"reset_kill_switch": true}` if killed) |
| `POST` | `/api/v1/automation/kill-switch` | Emergency stop: cancels pending PAPER orders, releases reservations & halts engine |
| `GET` | `/api/v1/automation/jobs` | Paginated idempotent job history (`job_type`, `status`) |
| `GET` | `/api/v1/automation/heartbeats` | Worker, Beat & API heartbeats |
| `GET` | `/api/v1/automation/alerts` | Monitoring alerts (pending order age, stale quotes, drawdown, recovery) |
| `POST` | `/api/v1/automation/alerts/{alert_id}/acknowledge` | Acknowledge an alert |
| `GET` | `/api/v1/automation/reports/daily` | List daily operational & PAPER portfolio reports (`Asia/Kolkata`) |
| `GET` | `/api/v1/automation/reports/daily/{report_date}` | Fetch a specific IST daily report (`YYYY-MM-DD`) |
| `POST` | `/api/v1/automation/reports/daily/generate` | Generate/refresh an IST daily report |
| `POST` | `/api/v1/automation/run/market-data` | Manually trigger market-data sync (`force=true` bypasses session window) |
| `POST` | `/api/v1/automation/run/cycle` | Manually trigger strategy / optional AI / approved PAPER order cycle |
| `POST` | `/api/v1/automation/run/monitor` | Manually trigger independent pending-order and open-position monitor |
| `POST` | `/api/v1/automation/run/recover` | Recover stale `RUNNING` jobs and mark expired worker heartbeats offline |

## Running Tests & Checks

### Backend

```bash
cd backend
.venv/bin/pytest
.venv/bin/ruff check src tests alembic
.venv/bin/mypy src
```

### Frontend

```bash
cd frontend
npm test
npm run typecheck
npm run lint
npm run build
```

---

## Explicit Non-Goals (Through Phase 11)

The following are intentionally **not** implemented yet:
- Broker order execution or real-money transactions (`LIVE` mode)
- Multi-user authentication (single-user localhost-only foundation)

## Phase 10 forward testing

From `backend`, run `.venv/bin/alembic upgrade head` before restarting the local API.
Revision `20270102_0009` adds two isolated tables. Check `/ready` and the
forward endpoints in `/docs`. To roll back application code, retain the tables
and archive journals before any downgrade, which deletes experiment data.
No new settings are required.

1. Configure read-only Angel One ingestion, verify the NSE holiday file for the
   whole test period and select realistic existing PAPER fee, spread and
   slippage settings in basis points. Defaults can be zero. Quote refresh and
   `GET /api/v1/market-data/quotes` expose instrument and quote UUIDs.
2. Send `POST /api/v1/forward-tests` with a body like the following, replacing
   the instrument ID and illustrative review thresholds. Save the returned run_id.

```json
{
  "instrument_id": "00000000-0000-4000-8000-000000000001",
  "days": 75, "capital": "100000", "rule": "momentum-v1", "ai": "model-prompt-v3",
  "max_drawdown_pct": "5", "min_reliability_pct": "95", "min_closed_trades": 3
}
```

3. Starting tomorrow IST, submit one paired observation each scheduled NSE
   session at a consistent time during market hours. Use
   `POST /api/v1/forward-tests/{run_id}/sessions` with the latest fresh
   Angel One quote ID and contemporaneous producer outputs.

```json
{
  "quote_id": "00000000-0000-4000-8000-000000000002",
  "rule": {"version": "momentum-v1", "action": "BUY", "reason": "signal active"},
  "ai": {"version": "model-prompt-v3", "action": "HOLD", "reason": "low confidence"}
}
```

The caller supplies BUY, SELL, HOLD or ERROR and a non-sensitive rationale.
Use ERROR for unavailable producers. This API trusts producer attribution and
does not schedule inference, train models or verify model provenance. Include
an optional `ml` version at enrollment and matching `ml` decision each day for
an independent third account. Version changes require a new run. Invalid
requests and duplicate submissions return errors without changing the journal.

4. GET the same sessions URL for the chronological audit trail. GET
   `/api/v1/forward-tests/{run_id}` for the frozen plan and comparison.
   Each account starts with equal virtual INR. The combined account requires
   matching votes. Each can hold one long lot. Pending trades execute only at
   the next scheduled session's observation and expire if missed. Fills use
   adverse tick rounding, half spread and slippage plus fees. Costs include
   price impact once. Taxes, dividends and corporate actions are excluded.
   Remaining holdings are marked at the last observation without forced sale.
   UP, DOWN and FLAT group interval net P&L and costs by the instrument's
   change since the previous observation, including gaps. INITIAL is the first mark.

Net return and peak drawdown use sampled equity after costs. Reliability is
the percentage of due sessions with valid producer output, counting today's
session when observed or closed. Disagreement is a valid outcome. After
60–90 full calendar days, positive net return, sufficient closed trades,
minimum reliability and the drawdown ceiling permit MANUAL_REVIEW only.
Inspect missing sessions, costs and condition coverage before drawing conclusions.
No review outcome changes execution settings or routes orders.
