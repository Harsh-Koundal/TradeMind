"""Shared FastAPI dependencies reading app-scoped settings, engine, and DB sessions."""

from collections.abc import Generator
from typing import cast

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from trademind.automation.service import AutomationService
from trademind.core.config import Settings
from trademind.db.session import session_scope
from trademind.market_data.calendar import NSEMarketCalendar
from trademind.services.market_data import MarketDataService
from trademind.services.research import ResearchService


def get_app_settings(request: Request) -> Settings:
    """Return validated settings attached to app state."""
    return cast(Settings, request.app.state.settings)


def get_db_engine(request: Request) -> Engine:
    """Return SQLAlchemy engine attached to app state."""
    return cast(Engine, request.app.state.engine)


def get_db_session(request: Request) -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy session scoped to the HTTP request."""
    factory = cast(sessionmaker[Session], request.app.state.session_factory)
    yield from session_scope(factory)


def get_market_data_service(request: Request) -> MarketDataService:
    """Return the app-scoped MarketDataService."""
    return cast(MarketDataService, request.app.state.market_data_service)


def get_nse_calendar(request: Request) -> NSEMarketCalendar:
    """Return the app-scoped NSEMarketCalendar."""
    return cast(NSEMarketCalendar, request.app.state.nse_calendar)


def get_research_service(request: Request) -> ResearchService:
    """Return the app-scoped ResearchService."""
    return cast(ResearchService, request.app.state.research_service)


def get_automation_service(request: Request) -> AutomationService:
    """Return the app-scoped AutomationService."""
    return cast(AutomationService, request.app.state.automation_service)
