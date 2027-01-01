"""SQLAlchemy engine management, session factory, and connectivity probes."""

from collections.abc import Generator
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from trademind.core.config import Settings

ALEMBIC_INI_PATH = Path(__file__).resolve().parents[3] / "alembic.ini"


def build_engine(settings: Settings) -> Engine:
    """Create a configured SQLAlchemy engine without logging credentials."""
    raw_url = settings.database_url_value
    url = make_url(raw_url)
    kwargs: dict[str, Any] = {
        "pool_pre_ping": True,
        "future": True,
    }

    if url.get_backend_name() == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs.update(
            {
                "pool_size": settings.DB_POOL_SIZE,
                "max_overflow": settings.DB_MAX_OVERFLOW,
                "pool_timeout": settings.DB_POOL_TIMEOUT_SECONDS,
                "connect_args": {"connect_timeout": settings.DB_CONNECT_TIMEOUT_SECONDS},
            }
        )

    return create_engine(raw_url, **kwargs)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a non-autocommit sessionmaker bound to the provided engine."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a database session and ensure clean rollback on errors and close."""
    session = factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ping_database(engine: Engine) -> tuple[bool, str]:
    """Execute a lightweight SELECT 1 probe against the configured database."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "Database connection is healthy."
    except SQLAlchemyError as exc:
        return False, f"Database unavailable ({type(exc).__name__})."


def get_expected_alembic_heads() -> set[str] | None:
    """Return the set of head revision IDs declared in Alembic scripts, if available."""
    if not ALEMBIC_INI_PATH.is_file():
        return None
    config = Config(str(ALEMBIC_INI_PATH))
    config.set_main_option("script_location", str(ALEMBIC_INI_PATH.parent / "alembic"))
    script_dir = ScriptDirectory.from_config(config)
    return set(script_dir.get_heads())


def check_migrations_status(engine: Engine) -> tuple[str, str]:
    """Verify whether the database schema matches the expected Alembic head revision."""
    expected_heads = get_expected_alembic_heads()
    if expected_heads is None:
        return "pending", "Alembic configuration not found."

    try:
        with engine.connect() as conn:
            if not inspect(conn).has_table("alembic_version"):
                return (
                    "pending",
                    "Database schema has not been initialized (run alembic upgrade head).",
                )
            rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
            current_revisions = {str(row[0]) for row in rows}
    except SQLAlchemyError as exc:
        return "unavailable", f"Could not inspect schema version ({type(exc).__name__})."

    if current_revisions == expected_heads:
        joined = ", ".join(sorted(current_revisions))
        return "ok", f"Schema is at head revision ({joined})."

    current_label = ", ".join(sorted(current_revisions)) or "none"
    expected_label = ", ".join(sorted(expected_heads)) or "none"
    return (
        "pending",
        f"Schema revision mismatch (current: {current_label}, expected: {expected_label}).",
    )
