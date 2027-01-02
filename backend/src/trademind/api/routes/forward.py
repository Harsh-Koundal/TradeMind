"""Single-user PAPER experiments with at most 90 journal rows each."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.services import forward

forward_router = APIRouter(prefix="/forward-tests", tags=["forward-tests"])
DB = Annotated[Session, Depends(get_db_session)]


@forward_router.post("", status_code=201)
def enroll(
    request: forward.Experiment, db: DB, settings: Annotated[Settings, Depends(get_app_settings)]
) -> dict[str, UUID]:
    return {"run_id": forward.create(db, settings, request)}


@forward_router.post("/{run_id}/sessions", status_code=201)
def record(run_id: UUID, batch: forward.Batch, db: DB) -> forward.Observation:
    return forward.observe(db, run_id, batch)


@forward_router.get("/{run_id}/sessions")
def journal(run_id: UUID, db: DB) -> list[forward.Observation]:
    return forward.history(db, run_id)[1]


@forward_router.get("/{run_id}")
def comparison(run_id: UUID, db: DB) -> forward.Report:
    return forward.report(db, run_id)
