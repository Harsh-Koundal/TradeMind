"""Structured logging with request correlation IDs and sensitive data redaction."""

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "database_url",
    "dsn",
)

# Redacts URL credentials like postgresql+psycopg://user:secret@host/db
_URL_CREDENTIAL_PATTERN = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://[^:/@\s]+:)([^@/\s]+)(@)")
# Redacts Bearer tokens if accidentally logged in plain text
_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_text(value: str) -> str:
    """Redact credentials inside URLs and bearer tokens in log strings."""
    redacted = _URL_CREDENTIAL_PATTERN.sub(r"\1***REDACTED***\3", value)
    return _BEARER_PATTERN.sub(r"\1***REDACTED***", redacted)


def redact_value(key: str, value: Any) -> Any:
    """Recursively redact sensitive keys and credential patterns."""
    key_lower = key.lower()
    if any(token in key_lower for token in _SENSITIVE_KEY_SUBSTRINGS):
        return "***REDACTED***"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(key, item) for item in value]
    return value


class RequestContextFilter(logging.Filter):
    """Attach the active request correlation ID to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        return True


class JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON logs safe for local inspection and aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "request_id": getattr(record, "request_id", "-"),
        }

        for attr, val in record.__dict__.items():
            if attr in _STANDARD_RECORD_ATTRS or attr in payload or attr.startswith("_"):
                continue
            payload[attr] = redact_value(attr, val)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str)


class ConsoleLogFormatter(logging.Formatter):
    """Human-readable structured formatter for local terminal development."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        req_id = getattr(record, "request_id", "-")
        msg = redact_text(record.getMessage())
        line = f"{ts} | {record.levelname:<8} | {record.name} | req={req_id} | {msg}"
        if record.exc_info:
            line = f"{line}\n{redact_text(self.formatException(record.exc_info))}"
        return line


def configure_logging(*, level: str = "INFO", log_format: str = "json") -> None:
    """Configure root logging handlers with structured output and redaction."""
    root = logging.getLogger()
    root.setLevel(level.upper())
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestContextFilter())
    if log_format == "console":
        handler.setFormatter(ConsoleLogFormatter())
    else:
        handler.setFormatter(JsonLogFormatter())
    root.addHandler(handler)

    # Reduce noisy duplicate access logs; our middleware logs structured request entries.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
