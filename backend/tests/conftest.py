"""Shared pytest fixtures for TradeMind AI Phase 0 tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import Connection

from trademind.core.config import Settings
from trademind.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def make_alembic_config(database_url: str, *, connection: Connection | None = None) -> Config:
    """Create an Alembic Config pointing at the repo's migrations and target URL."""
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    cfg.attributes["skip_logging_config"] = True
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def build_test_settings(database_url: str, **overrides: object) -> Settings:
    """Create validated test Settings without reading host `.env` files."""
    base: dict[str, object] = {
        "APP_ENV": "test",
        "EXECUTION_MODE": "PAPER",
        "HOST": "127.0.0.1",
        "PORT": 8000,
        "LOG_LEVEL": "INFO",
        "LOG_FORMAT": "json",
        "DATABASE_URL": database_url,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


@pytest.fixture()
def migrated_sqlite_engine(tmp_path: Path) -> Iterator[tuple[Engine, str]]:
    """Provision a temporary SQLite DB migrated to Alembic head with FK enforcement."""
    db_path = tmp_path / "trademind_test.db"
    db_url = f"sqlite+pysqlite:///{db_path}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    with engine.begin() as conn:
        cfg = make_alembic_config(db_url, connection=conn)
        command.upgrade(cfg, "head")

    try:
        yield engine, db_url
    finally:
        engine.dispose()


@pytest.fixture()
def api_client(migrated_sqlite_engine: tuple[Engine, str]) -> Iterator[TestClient]:
    """Return a FastAPI TestClient wired to a migrated temporary database."""
    engine, db_url = migrated_sqlite_engine
    settings = build_test_settings(db_url)
    app = create_app(settings, engine=engine)
    with TestClient(app) as client:
        yield client
