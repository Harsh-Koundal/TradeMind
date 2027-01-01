"""Tests for strict environment variable validation and safety defaults."""

import pytest
from pydantic import ValidationError

from trademind.core.config import Settings
from trademind.domain.enums import ExecutionMode


def _make_settings(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]


def test_valid_postgresql_defaults() -> None:
    settings = _make_settings(DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/trademind")
    assert settings.EXECUTION_MODE == ExecutionMode.PAPER
    assert settings.HOST == "127.0.0.1"
    assert settings.is_localhost_only is True
    assert settings.ALLOW_NON_LOCALHOST_BIND is False
    assert settings.PORT == 8000
    assert settings.CORS_ORIGINS == ["http://127.0.0.1:5173", "http://localhost:5173"]


def test_missing_database_url_fails_validation() -> None:
    with pytest.raises(ValidationError):
        _make_settings()


@pytest.mark.parametrize("bad_mode", ["LIVE", "REAL", "paper", "SIMULATED", ""])
def test_non_paper_execution_mode_rejected(bad_mode: str) -> None:
    with pytest.raises(ValidationError, match="PAPER"):
        _make_settings(
            EXECUTION_MODE=bad_mode,
            DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/trademind",
        )


def test_non_localhost_bind_rejected_by_default() -> None:
    with pytest.raises(ValidationError, match="loopback"):
        _make_settings(
            HOST="0.0.0.0",
            DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/trademind",
        )


def test_non_localhost_bind_allowed_only_with_explicit_override() -> None:
    settings = _make_settings(
        HOST="0.0.0.0",
        ALLOW_NON_LOCALHOST_BIND=True,
        DATABASE_URL="postgresql+psycopg://user:pass@postgres:5432/trademind",
    )
    assert settings.HOST == "0.0.0.0"
    assert settings.is_localhost_only is False


def test_sqlite_rejected_outside_test_env() -> None:
    with pytest.raises(ValidationError, match="Unsupported DATABASE_URL scheme"):
        _make_settings(
            APP_ENV="development",
            DATABASE_URL="sqlite+pysqlite:///:memory:",
        )


def test_sqlite_allowed_in_test_env() -> None:
    settings = _make_settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+pysqlite:///:memory:",
    )
    assert settings.APP_ENV == "test"


def test_wildcard_cors_rejected() -> None:
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        _make_settings(
            CORS_ORIGINS="*",
            DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/trademind",
        )


def test_comma_separated_cors_parsed() -> None:
    settings = _make_settings(
        CORS_ORIGINS="http://127.0.0.1:5173, http://localhost:3000",
        DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/trademind",
    )
    assert settings.CORS_ORIGINS == ["http://127.0.0.1:5173", "http://localhost:3000"]


def test_invalid_port_rejected() -> None:
    with pytest.raises(ValidationError):
        _make_settings(
            PORT=70000,
            DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/trademind",
        )


def test_database_url_is_secret_str() -> None:
    secret_dsn = "postgresql+psycopg://user:super_secret_pw@127.0.0.1:5432/trademind"
    settings = _make_settings(DATABASE_URL=secret_dsn)
    assert "super_secret_pw" not in repr(settings)
    assert "super_secret_pw" not in str(settings.DATABASE_URL)
