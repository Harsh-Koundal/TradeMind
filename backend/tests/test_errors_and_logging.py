"""Tests for structured JSON logging, redaction, and centralized error handling."""

import json
import logging

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.conftest import build_test_settings
from trademind.core.errors import AppError
from trademind.core.logging import JsonLogFormatter, redact_text, redact_value
from trademind.main import create_app


def test_redact_text_masks_dsn_credentials_and_bearer_tokens() -> None:
    raw = "connect postgresql+psycopg://alice:s3cr3tPass@localhost:5432/db with Bearer tok_abc.123"
    result = redact_text(raw)
    assert "s3cr3tPass" not in result
    assert "tok_abc.123" not in result
    assert "***REDACTED***" in result


def test_redact_value_masks_sensitive_keys() -> None:
    redacted = redact_value("context", {"database_url": "secret", "api_key": "123", "status": "ok"})
    assert redacted == {
        "database_url": "***REDACTED***",
        "api_key": "***REDACTED***",
        "status": "ok",
    }


def test_json_log_formatter_emits_valid_json() -> None:
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="trademind.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Connected to postgresql+psycopg://u:pw@db/app",
        args=(),
        exc_info=None,
    )
    record.request_id = "req-123"
    record.password = "top-secret"  # type: ignore[attr-defined]
    parsed = json.loads(formatter.format(record))
    assert parsed["request_id"] == "req-123"
    assert "pw" not in parsed["message"]
    assert parsed["password"] == "***REDACTED***"


def test_error_handlers_and_security_headers(migrated_sqlite_engine: tuple[Engine, str]) -> None:
    engine, db_url = migrated_sqlite_engine
    app = create_app(build_test_settings(db_url), engine=engine)

    @app.get("/test/app-error")
    def _raise_app_error() -> None:
        raise AppError(code="CUSTOM_FAILURE", message="Known failure.", status_code=400)

    @app.get("/test/boom")
    def _raise_unexpected() -> None:
        raise RuntimeError("sensitive internal trace details")

    with TestClient(app, raise_server_exceptions=False) as client:
        # 404 envelope + safe request ID propagation
        r404 = client.get("/does-not-exist", headers={"X-Request-ID": "valid_req-42"})
        assert r404.status_code == 404
        assert r404.headers["X-Request-ID"] == "valid_req-42"
        assert r404.headers["X-Content-Type-Options"] == "nosniff"
        assert r404.headers["X-Frame-Options"] == "DENY"
        assert r404.headers["Referrer-Policy"] == "no-referrer"
        assert r404.json()["error"]["code"] == "NOT_FOUND"
        assert r404.json()["error"]["request_id"] == "valid_req-42"

        # Invalid request ID header replaced with generated UUID
        r_bad_id = client.get("/health", headers={"X-Request-ID": "bad\nheader"})
        assert r_bad_id.headers["X-Request-ID"] != "bad\nheader"

        # Custom AppError
        r_app = client.get("/test/app-error")
        assert r_app.status_code == 400
        assert r_app.json()["error"]["code"] == "CUSTOM_FAILURE"

        # Unexpected exception never leaks internal message/traceback
        r500 = client.get("/test/boom")
        assert r500.status_code == 500
        assert r500.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
        assert "sensitive internal trace details" not in r500.text
