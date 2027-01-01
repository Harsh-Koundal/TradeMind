"""Local synchronous replay, saved reports and isolated simulation ledgers."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.domain.backtests import BacktestRequest, Report, Summary
from trademind.domain.portfolio import Entry
from trademind.services import backtests

backtests_router = APIRouter(prefix="/backtests", tags=["backtests"])
DB = Annotated[Session, Depends(get_db_session)]
Config = Annotated[Settings, Depends(get_app_settings)]
Limit = Annotated[int, Query(ge=1, le=200)]


@backtests_router.post("", status_code=201)
def create(request: BacktestRequest, db: DB, settings: Config) -> Report:
    return backtests.run_backtest(db, settings, request)


@backtests_router.get("")
def history(
    db: DB, limit: Limit = 20, offset: Annotated[int, Query(ge=0, le=1000000)] = 0
) -> list[Summary]:
    return backtests.history(db, limit, offset)


@backtests_router.get("/{run_id}")
def detail(run_id: UUID, db: DB) -> Report:
    return backtests.detail(db, run_id)


@backtests_router.post("/{run_id}/replay", status_code=201)
def replay(run_id: UUID, db: DB, settings: Config) -> Report:
    return backtests.run_backtest(db, settings, run_id)


@backtests_router.get("/{run_id}/ledger/{portfolio}")
def ledger(
    run_id: UUID,
    portfolio: str,
    db: DB,
    limit: Limit = 50,
    after: Annotated[int, Query(ge=0, le=2147483647)] = 0,
) -> list[Entry]:
    return backtests.journal(db, run_id, portfolio, after, limit)
