"""Shared runtime factory used by both FastAPI API and Celery worker/beat processes."""

from dataclasses import dataclass
from functools import lru_cache

import redis
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from trademind.ai.gateway import Gateway, build_provider
from trademind.automation.locks import build_redis_client
from trademind.automation.service import AutomationService
from trademind.core.config import Settings, get_settings
from trademind.core.logging import configure_logging
from trademind.db.session import build_engine, create_session_factory
from trademind.market_data.calendar import NSEMarketCalendar
from trademind.market_data.factory import build_market_data_provider, build_nse_calendar
from trademind.market_data.provider import MarketDataProvider
from trademind.services.market_data import MarketDataService
from trademind.services.research import ResearchService


@dataclass
class AutomationRuntime:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    calendar: NSEMarketCalendar
    market_data_provider: MarketDataProvider
    market_data_service: MarketDataService
    research_service: ResearchService
    ai_gateway: Gateway
    redis_client: redis.Redis
    service: AutomationService

    def close(self) -> None:
        close_fn = getattr(self.market_data_provider, "close", None)
        if callable(close_fn):
            close_fn()
        self.engine.dispose()


def build_automation_service(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    calendar: NSEMarketCalendar,
    market_data_service: MarketDataService,
    research_service: ResearchService,
    ai_gateway: Gateway,
    redis_client: redis.Redis | None,
) -> AutomationService:
    """Construct an AutomationService sharing existing app-scoped dependencies."""
    return AutomationService(
        session_factory=session_factory,
        settings=settings,
        calendar=calendar,
        market_data_service=market_data_service,
        research_service=research_service,
        ai_gateway=ai_gateway,
        redis_client=redis_client,
    )


@lru_cache(maxsize=1)
def get_worker_runtime() -> AutomationRuntime:
    """Lazily initialize the singleton runtime inside a Celery worker process."""
    settings = get_settings()
    configure_logging(level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)
    engine = build_engine(settings)
    session_factory = create_session_factory(engine)
    calendar = build_nse_calendar(settings)
    provider = build_market_data_provider(settings, calendar=calendar)
    md_service = MarketDataService(provider=provider, calendar=calendar, settings=settings)
    research_service = ResearchService()
    ai_gateway = Gateway(build_provider(settings))
    redis_client = build_redis_client(settings.redis_url_value)
    service = build_automation_service(
        session_factory=session_factory,
        settings=settings,
        calendar=calendar,
        market_data_service=md_service,
        research_service=research_service,
        ai_gateway=ai_gateway,
        redis_client=redis_client,
    )
    return AutomationRuntime(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        calendar=calendar,
        market_data_provider=provider,
        market_data_service=md_service,
        research_service=research_service,
        ai_gateway=ai_gateway,
        redis_client=redis_client,
        service=service,
    )
