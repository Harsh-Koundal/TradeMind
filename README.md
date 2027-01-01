# TradeMind AI

Locally hosted, single-user algorithmic stock research and paper trading platform.

> **Phase 3 — Virtual INR portfolio**
> All balances and transactions are simulated. Broker access remains read-only.

---

## Architecture

```text
TradeMind/
├── docker-compose.yaml        # Docker Compose stack: postgres, backend, frontend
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

2. Build and start all three services (`postgres`, `backend`, `frontend`):

```bash
docker compose up --build -d
```

3. Verify services and health endpoints:

```bash
docker compose ps
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
curl http://127.0.0.1:8000/api/v1/system/info
```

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
# Only on a disposable database, as this removes the portfolio ledger
.venv/bin/alembic downgrade -1
# Check current revision
.venv/bin/alembic current
```

Database tables (all monetary columns fixed-precision `Numeric(18, 4)`, quantities `Numeric(18, 6)`):
- Phase 0: `instruments`, `paper_accounts`, `paper_positions`, `paper_orders`, `paper_fills`
- Phase 1 (`20270101_0002`): `instrument_provider_mappings`, `ohlcv_candles`, `market_quotes`, `market_data_sync_runs`
- Phase 2 (`20270101_0003`): `signal_candidates`
- Phase 3 (`20270101_0004`): `portfolio_ledger`, reservation and accounting columns on paper accounts and positions

## Virtual INR portfolio

Back up the database and run the upgrade above before starting the new backend.
The migration takes table locks and backfills existing position costs from average cost and quantity.
Verify the revision with `alembic current` and check the portfolio endpoint.
After any postings, prefer a forward fix or restore a consistent backup. A downgrade
drops the ledger and reservations while leaving the cash and share balances in place.

Optional `PORTFOLIO_STARTING_CAPITAL=200` sets the positive INR opening balance
for the dedicated local PAPER account. The first successful portfolio request
creates it once with an OPEN entry. Changing the setting later has no effect.
Keep the single-user API on localhost. There is no brokerage balance sync or order submission.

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
  for cash and per instrument for shares. No fees or taxes are modeled.

Sales realize proceeds less proportional weighted-average cost, allocating the
remaining basis on full exit. Equity equals available plus reserved cash plus
the value of all shares, including reserved shares. Unrealized P&L is that share
value less remaining cost. Valuation uses the configured provider's latest stored
quote, which may be stale or synthetic. Check `quote_fetched_at`. A missing quote
has a null price and timestamp and uses cost basis for valuation.

---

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

## Explicit Non-Goals (Through Phase 3)

The following are intentionally **not** implemented yet:
- Backtesting engines
- AI/LLM research pipelines
- Broker order execution or real-money transactions (`LIVE` mode)
- Paper order matching/execution engine
- Multi-user authentication (single-user localhost-only foundation)
