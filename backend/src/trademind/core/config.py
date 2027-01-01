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
from functools import lru_cache
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from trademind.domain.enums import Currency, ExecutionMode

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
POSTGRES_SCHEMES = frozenset({"postgresql", "postgresql+psycopg", "postgresql+psycopg2"})
TEST_SQLITE_SCHEMES = frozenset({"sqlite", "sqlite+pysqlite"})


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

    HOST: str = "127.0.0.1"
    PORT: int = Field(default=8000, ge=1, le=65535)
    ALLOW_NON_LOCALHOST_BIND: bool = False

    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )

    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOG_FORMAT: Literal["json", "console"] = "json"

    DEFAULT_BASE_CURRENCY: Currency = Currency.USD

    DATABASE_URL: SecretStr
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=50)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=50)
    DB_POOL_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)
    DB_CONNECT_TIMEOUT_SECONDS: int = Field(default=5, ge=1, le=30)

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

        return self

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
