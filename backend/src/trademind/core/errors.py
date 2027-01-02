"""Typed application exceptions and centralized FastAPI error handlers."""

import logging
import re
from http import HTTPStatus
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from trademind.core.logging import request_id_ctx

logger = logging.getLogger(__name__)

SAFE_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def resolve_request_id(header_value: str | None) -> str:
    """Accept a safe client-provided correlation ID or generate a fresh UUID4."""
    if header_value and SAFE_REQUEST_ID_PATTERN.match(header_value):
        return header_value
    return str(uuid4())


class AppError(Exception):
    """Base structured exception mapped to a consistent HTTP JSON error payload."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class NotFoundError(AppError):
    """Raised when a requested domain resource does not exist."""

    def __init__(self, message: str = "Resource not found.", details: Any = None) -> None:
        super().__init__(
            code="NOT_FOUND",
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            details=details,
        )


class ConflictError(AppError):
    """Raised on uniqueness or state conflicts."""

    def __init__(self, message: str = "Resource conflict.", details: Any = None) -> None:
        super().__init__(
            code="CONFLICT",
            message=message,
            status_code=status.HTTP_409_CONFLICT,
            details=details,
        )


class UnsupportedExecutionModeError(AppError):
    """Raised if any code path attempts non-PAPER execution."""

    def __init__(self, mode: str) -> None:
        super().__init__(
            code="UNSUPPORTED_EXECUTION_MODE",
            message=(
                f"Execution mode {mode!r} is not supported. "
                "TradeMind AI only supports PAPER mode."
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )


class DatabaseUnavailableError(AppError):
    """Raised when the database cannot be reached."""

    def __init__(self, message: str = "Database is currently unavailable.") -> None:
        super().__init__(
            code="DATABASE_UNAVAILABLE",
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class MarketDataProviderError(AppError):
    """Raised when an upstream market-data provider call fails."""

    def __init__(
        self,
        message: str = "Market-data provider request failed.",
        *,
        code: str = "MARKET_DATA_PROVIDER_ERROR",
        status_code: int = status.HTTP_502_BAD_GATEWAY,
        details: Any = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)


class ReadOnlyViolationError(AppError):
    """Raised if any broker adapter attempts a non-read-only or order endpoint."""

    def __init__(self, path: str) -> None:
        super().__init__(
            code="READ_ONLY_VIOLATION",
            message=(
                f"Blocked disallowed broker endpoint {path!r}. "
                "The Angel One adapter is strictly read-only."
            ),
            status_code=status.HTTP_403_FORBIDDEN,
        )


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
) -> JSONResponse:
    req_id = request_id_ctx.get()
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": req_id,
                "details": details,
            }
        },
        headers={"X-Request-ID": req_id},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach centralized JSON exception handlers that never leak internal details."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "Handled application error",
            extra={"error_code": exc.code, "status_code": exc.status_code},
        )
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "Invalid value.")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return _error_response(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            message="Request validation failed.",
            details=sanitized_errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=message,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled internal server error",
            extra={
                "method": request.method,
                "path": request.url.path,
                "error_type": type(exc).__name__,
            },
        )
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected internal error occurred.",
        )
