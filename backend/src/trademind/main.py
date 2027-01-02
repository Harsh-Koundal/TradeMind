"""FastAPI application factory and ASGI entrypoint for TradeMind AI Phase 0."""

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import redis
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine

from trademind.ai.gateway import Gateway, build_provider
from trademind.ai.providers import AIProvider
from trademind.api.router import api_v1_router
from trademind.api.routes.health import health_router
from trademind.automation.locks import build_redis_client
from trademind.automation.runtime import build_automation_service
from trademind.core.config import Settings, get_settings
from trademind.core.errors import register_exception_handlers, resolve_request_id
from trademind.core.logging import configure_logging, request_id_ctx
from trademind.db.session import build_engine, create_session_factory
from trademind.market_data.factory import build_market_data_provider, build_nse_calendar
from trademind.market_data.provider import MarketDataProvider
from trademind.services.market_data import MarketDataService
from trademind.services.research import ResearchService

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    market_data_provider: MarketDataProvider | None = None,
    ai_provider: AIProvider | None = None,
    redis_client: redis.Redis | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(
        level=resolved_settings.LOG_LEVEL,
        log_format=resolved_settings.LOG_FORMAT,
    )

    owns_engine = engine is None
    resolved_engine = engine if engine is not None else build_engine(resolved_settings)
    session_factory = create_session_factory(resolved_engine)
    calendar = build_nse_calendar(resolved_settings)
    resolved_provider = (
        market_data_provider
        if market_data_provider is not None
        else build_market_data_provider(resolved_settings, calendar=calendar)
    )
    market_data_service = MarketDataService(
        provider=resolved_provider,
        calendar=calendar,
        settings=resolved_settings,
    )
    research_service = ResearchService()
    ai_gateway = Gateway(ai_provider or build_provider(resolved_settings))
    resolved_redis = (
        redis_client
        if redis_client is not None
        else (
            build_redis_client(resolved_settings.redis_url_value)
            if resolved_settings.APP_ENV != "test"
            else None
        )
    )
    automation_service = build_automation_service(
        session_factory=session_factory,
        settings=resolved_settings,
        calendar=calendar,
        market_data_service=market_data_service,
        research_service=research_service,
        ai_gateway=ai_gateway,
        redis_client=resolved_redis,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting TradeMind AI backend",
            extra={
                "app_env": resolved_settings.APP_ENV,
                "version": resolved_settings.APP_VERSION,
                "execution_mode": resolved_settings.EXECUTION_MODE.value,
                "host": resolved_settings.HOST,
                "port": resolved_settings.PORT,
                "localhost_only": resolved_settings.is_localhost_only,
            },
        )
        try:
            yield
        finally:
            close_fn = getattr(resolved_provider, "close", None)
            if callable(close_fn) and market_data_provider is None:
                close_fn()
            if owns_engine:
                resolved_engine.dispose()
            logger.info("Stopped TradeMind AI backend")

    app = FastAPI(
        title=resolved_settings.APP_NAME,
        version=resolved_settings.APP_VERSION,
        description=(
            "Locally hosted, single-user algorithmic stock research and paper trading "
            "platform (Phase 8 — automated PAPER engine, Redis/Celery workers)."
        ),
        lifespan=lifespan,
    )

    app.state.settings = resolved_settings
    app.state.engine = resolved_engine
    app.state.session_factory = session_factory
    app.state.nse_calendar = calendar
    app.state.market_data_provider = resolved_provider
    app.state.market_data_service = market_data_service
    app.state.research_service = research_service
    app.state.ai_gateway = ai_gateway
    app.state.redis_client = resolved_redis
    app.state.automation_service = automation_service

    if resolved_settings.CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.CORS_ORIGINS,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Accept", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )

    @app.middleware("http")
    async def request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = resolve_request_id(request.headers.get("X-Request-ID"))
        token = request_id_ctx.set(req_id)
        started_at = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            logger.info(
                "HTTP request completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            request_id_ctx.reset(token)

        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_v1_router)

    return app
