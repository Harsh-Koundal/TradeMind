"""Local paper accounting endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.domain.portfolio import Entry, Portfolio, Transaction
from trademind.services import portfolio

portfolio_router = APIRouter(prefix="/portfolio", tags=["portfolio"])
Database = Annotated[Session, Depends(get_db_session)]
Config = Annotated[Settings, Depends(get_app_settings)]


@portfolio_router.get("")
def get_portfolio(db: Database, settings: Config) -> Portfolio:
    return portfolio.snapshot(db, settings)


@portfolio_router.post("/transactions", status_code=201)
def record_transaction(transaction: Transaction, db: Database, settings: Config) -> Entry:
    return portfolio.post(db, settings, transaction)


@portfolio_router.get("/ledger")
def get_ledger(
    db: Database,
    settings: Config,
    after: Annotated[int, Query(ge=0, le=2147483647)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Entry]:
    return portfolio.ledger(db, settings, after, limit)
