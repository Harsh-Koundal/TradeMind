"""Validated environment configuration for TradeMind AI.

Key safety invariants enforced at startup:
- Only `EXECUTION_MODE=PAPER` is accepted.
- Host binding defaults to `127.0.0.1` and refuses non-loopback hosts unless
  `ALLOW_NON_LOCALHOST_BIND=true` is explicitly set (e.g. inside Docker containers
  where Compose still publishes ports strictly to `127.0.0.1`).
- `DATABASE_URL` is required and must use PostgreSQL (SQLite is allowed only in `test`).
- CORS origins must never contain wildcards (`*`).
"""

import json
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from trademind.domain.enums import (
    CandleInterval,
    Currency,
    ExecutionMode,
    MarketDataProviderName,
)
from trademind.domain.money import MoneyAmount, Quantity

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
POSTGRES_SCHEMES = frozenset({"postgresql", "postgresql+psycopg", "postgresql+psycopg2"})
TEST_SQLITE_SCHEMES = frozenset({"sqlite", "sqlite+pysqlite"})
REDIS_SCHEMES = frozenset({"redis", "rediss"})
ALLOWED_ANGEL_ONE_API_HOSTS = frozenset(
    {
        "apiconnect.angelone.in",
        "apiconnect-v2.angelone.in",
        "apiconnect.angelbroking.com",
    }
)
ALLOWED_ANGEL_ONE_MASTER_HOSTS = frozenset({"margincalculator.angelbroking.com"})


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    APP_NAME: str = Field(default="TradeMind AI", min_length=1, max_length=100)
    APP_ENV: Literal["development", "test", "production"] = "development"
    APP_VERSION: str = Field(default="0.1.0", min_length=1, max_length=32)

    EXECUTION_MODE: ExecutionMode = ExecutionMode.PAPER

    AI_PROVIDER: Literal["mock", "ollama", "openai"] = "mock"
    AI_MODEL: str = Field(default="", max_length=100, pattern=r"^[A-Za-z0-9_.:/-]*$")
    AI_EVIDENCE_FILE: str = ""
    AI_TIMEOUT_SECONDS: float = Field(default=15, ge=1, le=90)
    AI_CACHE_SECONDS: int = Field(default=60, ge=0, le=300)
    AI_DAILY_BUDGET_USD: Decimal = Field(default=Decimal(0), ge=0, le=10000, decimal_places=6)
    AI_MAX_USD_PER_MILLION_TOKENS: Decimal = Field(
        default=Decimal(0), ge=0, le=10000, decimal_places=6
    )
    OPENAI_API_KEY: SecretStr | None = None

    PAPER_MAX_EXPOSURE_INR: MoneyAmount = Field(default=Decimal("100000"), gt=0)
    PAPER_MAX_SYMBOL_INR: MoneyAmount = Field(default=Decimal("25000"), gt=0)
    PAPER_MAX_LOSS_INR: MoneyAmount = Field(default=Decimal("1000"), gt=0)
    PAPER_MAX_POSITIONS: int = Field(default=10, ge=1, le=10000)
    PAPER_FEE_BPS: int = Field(default=0, ge=0, le=1000)
    PAPER_SPREAD_BPS: int = Field(default=0, ge=0, le=1000)
    PAPER_SLIPPAGE_BPS: int = Field(default=0, ge=0, le=1000)
    PAPER_LOTS_PER_EVENT: int = Field(default=1, ge=1, le=1000000)

    HOST: str = "127.0.0.1"
    PORT: int = Field(default=8000, ge=1, le=65535)
    ALLOW_NON_LOCALHOST_BIND: bool = False

    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )

    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "console"] = "json"

    DEFAULT_BASE_CURRENCY: Currency = Currency.USD
    PORTFOLIO_STARTING_CAPITAL: MoneyAmount = Field(default=Decimal("200"), gt=0)

    DATABASE_URL: SecretStr
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=50)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=50)
    DB_POOL_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)
    DB_CONNECT_TIMEOUT_SECONDS: int = Field(default=5, ge=1, le=30)

    # Market Data (Phase 1 — strictly read-only)
    MARKET_DATA_PROVIDER: MarketDataProviderName = MarketDataProviderName.FIXTURE
    MARKET_DATA_DEFAULT_EXCHANGE: str = Field(default="NSE", min_length=2, max_length=16)
    MARKET_DATA_QUOTE_MAX_AGE_SECONDS: int = Field(default=120, ge=5, le=86400)
    MARKET_DATA_DAILY_CANDLE_MAX_AGE_DAYS: int = Field(default=4, ge=1, le=30)
    MARKET_DATA_INTRADAY_CANDLE_MAX_AGE_SECONDS: int = Field(default=900, ge=60, le=86400)
    MARKET_DATA_REQUEST_TIMEOUT_SECONDS: float = Field(default=10.0, ge=1.0, le=60.0)
    MARKET_DATA_MAX_RETRIES: int = Field(default=3, ge=0, le=6)
    MARKET_DATA_RETRY_BASE_SECONDS: float = Field(default=0.5, ge=0.0, le=10.0)
    MARKET_DATA_RETRY_MAX_SECONDS: float = Field(default=8.0, ge=0.1, le=60.0)
    NSE_HOLIDAYS_FILE: str | None = None

    # Angel One SmartAPI (read-only market data only; never used for orders)
    ANGELONE_API_KEY: SecretStr | None = None
    ANGELONE_CLIENT_CODE: str | None = None
    ANGELONE_PIN: SecretStr | None = None
    ANGELONE_TOTP_SECRET: SecretStr | None = None
    ANGELONE_BASE_URL: str = "https://apiconnect.angelone.in"
    ANGELONE_SCRIP_MASTER_URL: str = (
        "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
    )
    ANGELONE_CLIENT_LOCAL_IP: str = "127.0.0.1"
    ANGELONE_CLIENT_PUBLIC_IP: str = "127.0.0.1"
    ANGELONE_MAC_ADDRESS: str = "00:00:00:00:00:00"
    ANGELONE_HISTORICAL_RPS: float = Field(default=2.5, ge=0.1, le=3.0)
    ANGELONE_QUOTE_RPS: float = Field(default=1.0, ge=0.1, le=1.0)
    ANGELONE_MAX_QUOTE_BATCH_SIZE: int = Field(default=50, ge=1, le=50)

    # Phase 8 — Automation, Redis, Celery & Market-Aware Scheduling (PAPER mode only)
    REDIS_URL: SecretStr = Field(default=SecretStr("redis://127.0.0.1:6379/0"))
    CELERY_BROKER_URL: SecretStr | None = None
    CELERY_RESULT_BACKEND: SecretStr | None = None
    CELERY_TASK_ALWAYS_EAGER: bool = False
    AUTOMATION_ENABLED: bool = False
    AUTOMATION_AI_RESEARCH_ENABLED: bool = False
    AUTOMATION_AUTO_EXECUTE_APPROVED: bool = False
    AUTOMATION_SYMBOLS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "RELIANCE",
            "TCS",
            "INFY",
            "HDFCBANK",
            "ICICIBANK",
            "SBIN",
            "NIFTYBEES",
        ]
    )
    AUTOMATION_EXCHANGE: str = Field(default="NSE", min_length=2, max_length=16)
    AUTOMATION_INTERVAL: CandleInterval = CandleInterval.ONE_DAY
    AUTOMATION_STRATEGY_ID: str = Field(default="trend_following_ema_macd", min_length=1)
    AUTOMATION_ORDER_QUANTITY: Quantity = Field(default=Decimal("1"), gt=0)
    AUTOMATION_BENCHMARK_SYMBOL: str = Field(default="NIFTYBEES", min_length=1, max_length=32)
    AUTOMATION_MARKET_DATA_INTERVAL_SECONDS: int = Field(default=60, ge=10, le=3600)
    AUTOMATION_CYCLE_INTERVAL_SECONDS: int = Field(default=300, ge=30, le=86400)
    AUTOMATION_MONITOR_INTERVAL_SECONDS: int = Field(default=30, ge=5, le=600)
    AUTOMATION_HEARTBEAT_TTL_SECONDS: int = Field(default=90, ge=15, le=600)
    AUTOMATION_LOCK_TTL_SECONDS: int = Field(default=120, ge=15, le=1800)
    AUTOMATION_STALE_JOB_MINUTES: int = Field(default=10, ge=1, le=240)
    AUTOMATION_TASK_MAX_RETRIES: int = Field(default=3, ge=0, le=10)
    AUTOMATION_RETRY_BACKOFF_SECONDS: int = Field(default=10, ge=1, le=300)
    AUTOMATION_CANDLE_LOOKBACK_DAYS: int = Field(default=90, ge=5, le=730)
    AUTOMATION_PRE_OPEN_SYNC_HOUR_IST: int = Field(default=9, ge=0, le=23)
    AUTOMATION_PRE_OPEN_SYNC_MINUTE_IST: int = Field(default=0, ge=0, le=59)
    AUTOMATION_DAILY_REPORT_HOUR_IST: int = Field(default=15, ge=0, le=23)
    AUTOMATION_DAILY_REPORT_MINUTE_IST: int = Field(default=45, ge=0, le=59)
    AUTOMATION_PENDING_ORDER_MAX_AGE_MINUTES: int = Field(default=60, ge=1, le=10080)
    AUTOMATION_POSITION_LOSS_ALERT_PCT: Decimal = Field(
        default=Decimal("5.00"), gt=0, le=100
    )

    @field_validator("EXECUTION_MODE", mode="before")
    @classmethod
    def _enforce_paper_mode(cls, value: Any) -> ExecutionMode:
        if isinstance(value, ExecutionMode):
            return value
        if isinstance(value, str) and value == ExecutionMode.PAPER.value:
            return ExecutionMode.PAPER
        raise ValueError(
            f"Unsupported EXECUTION_MODE={value!r}. Only 'PAPER' is supported in TradeMind AI."
        )

    @field_validator("HOST")
    @classmethod
    def _validate_host_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("HOST must not be empty.")
        return stripped

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> list[str]:
        if isinstance(value, list):
            origins = [str(item).strip() for item in value if str(item).strip()]
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of origins.")
                origins = [str(item).strip() for item in parsed if str(item).strip()]
            else:
                origins = [item.strip() for item in raw.split(",") if item.strip()]
        else:
            raise ValueError("CORS_ORIGINS must be a comma-separated string or list.")

        for origin in origins:
            if "*" in origin:
                raise ValueError("Wildcard CORS origins ('*') are not allowed.")
            parsed_url = urlparse(origin)
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                raise ValueError(f"Invalid CORS origin URL: {origin!r}.")
        return origins

    @field_validator("AUTOMATION_SYMBOLS", mode="before")
    @classmethod
    def _parse_automation_symbols(cls, value: Any) -> list[str]:
        if isinstance(value, list):
            symbols = [str(item).strip().upper() for item in value if str(item).strip()]
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("AUTOMATION_SYMBOLS JSON value must be a list.")
                symbols = [str(item).strip().upper() for item in parsed if str(item).strip()]
            else:
                symbols = [item.strip().upper() for item in raw.split(",") if item.strip()]
        else:
            raise ValueError("AUTOMATION_SYMBOLS must be a comma-separated string or list.")
        return list(dict.fromkeys(symbols))

    @model_validator(mode="after")
    def _validate_cross_field_rules(self) -> "Settings":
        # Enforce localhost-only binding unless explicitly opted in (e.g. Docker container).
        if not self.ALLOW_NON_LOCALHOST_BIND and self.HOST not in LOOPBACK_HOSTS:
            raise ValueError(
                f"HOST={self.HOST!r} is not a loopback address. TradeMind AI defaults to "
                "localhost-only access (127.0.0.1, localhost, ::1). Set "
                "ALLOW_NON_LOCALHOST_BIND=true only when isolated behind localhost port mapping."
            )

        raw_dsn = self.DATABASE_URL.get_secret_value().strip()
        if not raw_dsn:
            raise ValueError("DATABASE_URL must not be empty.")

        parsed_dsn = urlparse(raw_dsn)
        scheme = parsed_dsn.scheme.lower()
        allowed_schemes = (
            POSTGRES_SCHEMES | TEST_SQLITE_SCHEMES
            if self.APP_ENV == "test"
            else POSTGRES_SCHEMES
        )
        if scheme not in allowed_schemes:
            allowed_list = ", ".join(sorted(allowed_schemes))
            raise ValueError(
                f"Unsupported DATABASE_URL scheme {scheme!r} for APP_ENV={self.APP_ENV!r}. "
                f"Allowed schemes: {allowed_list}."
            )

        if scheme in POSTGRES_SCHEMES and not parsed_dsn.hostname:
            raise ValueError("PostgreSQL DATABASE_URL must include a hostname.")

        # Validate Angel One HTTPS host allowlists (SSRF prevention).
        parsed_api_url = urlparse(self.ANGELONE_BASE_URL)
        if (
            parsed_api_url.scheme != "https"
            or parsed_api_url.hostname not in ALLOWED_ANGEL_ONE_API_HOSTS
        ):
            allowed_api = ", ".join(sorted(ALLOWED_ANGEL_ONE_API_HOSTS))
            raise ValueError(
                f"ANGELONE_BASE_URL must use HTTPS and an official host ({allowed_api})."
            )

        parsed_master_url = urlparse(self.ANGELONE_SCRIP_MASTER_URL)
        if (
            parsed_master_url.scheme != "https"
            or parsed_master_url.hostname not in ALLOWED_ANGEL_ONE_MASTER_HOSTS
        ):
            allowed_master = ", ".join(sorted(ALLOWED_ANGEL_ONE_MASTER_HOSTS))
            raise ValueError(
                f"ANGELONE_SCRIP_MASTER_URL must use HTTPS and an official host ({allowed_master})."
            )

        if self.MARKET_DATA_PROVIDER == MarketDataProviderName.ANGEL_ONE:
            missing = [
                name
                for name, val in (
                    ("ANGELONE_API_KEY", self.ANGELONE_API_KEY),
                    ("ANGELONE_CLIENT_CODE", self.ANGELONE_CLIENT_CODE),
                    ("ANGELONE_PIN", self.ANGELONE_PIN),
                    ("ANGELONE_TOTP_SECRET", self.ANGELONE_TOTP_SECRET),
                )
                if val is None
                or (
                    not val.get_secret_value().strip()
                    if isinstance(val, SecretStr)
                    else not val.strip()
                )
            ]
            if missing:
                joined = ", ".join(missing)
                raise ValueError(
                    f"MARKET_DATA_PROVIDER='angel_one' requires: {joined}."
                )

        if self.MARKET_DATA_RETRY_MAX_SECONDS < self.MARKET_DATA_RETRY_BASE_SECONDS:
            raise ValueError(
                "MARKET_DATA_RETRY_MAX_SECONDS must be >= MARKET_DATA_RETRY_BASE_SECONDS."
            )

        for env_name, secret_val in (
            ("REDIS_URL", self.REDIS_URL),
            ("CELERY_BROKER_URL", self.CELERY_BROKER_URL),
            ("CELERY_RESULT_BACKEND", self.CELERY_RESULT_BACKEND),
        ):
            if secret_val is None:
                continue
            raw_redis = secret_val.get_secret_value().strip()
            parsed_redis = urlparse(raw_redis)
            if parsed_redis.scheme.lower() not in REDIS_SCHEMES or not parsed_redis.hostname:
                raise ValueError(
                    f"{env_name} must use redis:// or rediss:// scheme and include a hostname."
                )

        return self

    @property
    def redis_url_value(self) -> str:
        """Return raw Redis URL (never log this)."""
        return self.REDIS_URL.get_secret_value()

    @property
    def celery_broker_url_value(self) -> str:
        """Return effective Celery broker URL (never log this)."""
        return (
            self.CELERY_BROKER_URL.get_secret_value()
            if self.CELERY_BROKER_URL is not None
            else self.redis_url_value
        )

    @property
    def celery_result_backend_value(self) -> str:
        """Return effective Celery result backend URL (never log this)."""
        return (
            self.CELERY_RESULT_BACKEND.get_secret_value()
            if self.CELERY_RESULT_BACKEND is not None
            else self.redis_url_value
        )

    @property
    def is_localhost_only(self) -> bool:
        """Whether the configured bind host is strictly loopback."""
        return self.HOST in LOOPBACK_HOSTS

    @property
    def database_url_value(self) -> str:
        """Return raw database URL for SQLAlchemy engine creation (never log this)."""
        return self.DATABASE_URL.get_secret_value()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated application settings."""
    return Settings()
