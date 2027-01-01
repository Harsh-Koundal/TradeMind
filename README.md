# TradeMind AI

Locally hosted, single-user algorithmic stock research and paper trading platform.

> **Phase 0 — Foundation (`PAPER` mode only)**  
> Trading strategies, AI research modules, broker order execution, and real-money transactions are **intentionally not implemented** in this phase.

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
│   │   ├── db/                # SQLAlchemy Base, ORM models, engine & migration probes
│   │   ├── services/          # Health, readiness, system info services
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

## API Endpoints (Phase 0)

| Method | Path | Purpose | Status Codes |
| --- | --- | --- | --- |
| `GET` | `/health` | Liveness probe (no DB dependency) | `200` |
| `GET` | `/ready` | Readiness probe (DB `SELECT 1` + Alembic head check) | `200`, `503` |
| `GET` | `/api/v1/system/info` | Non-sensitive platform metadata & Phase 0 capability flags | `200` |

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

---

## Database Migrations

```bash
cd backend
# Apply migrations
.venv/bin/alembic upgrade head
# Roll back one migration
.venv/bin/alembic downgrade -1
# Check current revision
.venv/bin/alembic current
```

Phase 0 creates foundational tables with fixed-precision `Numeric` columns and `CHECK` constraints:
`instruments`, `paper_accounts`, `paper_positions`, `paper_orders`, `paper_fills`.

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

## Explicit Phase 0 Non-Goals

The following are intentionally **not** implemented in Phase 0:
- Trading strategies or backtesting engines
- AI/LLM research pipelines or signal generation
- Market data ingestion connectors
- Broker integrations or order execution
- Real-money transactions or `LIVE` mode
- Multi-user authentication (single-user localhost-only foundation)
