"""Shared FastAPI dependencies reading app-scoped settings, engine, and DB sessions."""

from collections.abc import Generator
from typing import cast

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from trademind.core.config import Settings
from trademind.db.session import session_scope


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
