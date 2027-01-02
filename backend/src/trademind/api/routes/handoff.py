"""Local review endpoints only. No MCP transport, webhook or broker credentials."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.services import handoff


def private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


handoff_router = APIRouter(
    prefix="/paper-handoff", tags=["Personal paper review"], dependencies=[Depends(private)]
)
DB = Annotated[Session, Depends(get_db_session)]
Config = Annotated[Settings, Depends(get_app_settings)]


@handoff_router.get("")
def status(db: DB) -> handoff.State:
    return handoff.state(db)


@handoff_router.post("/preview")
def preview(ticket: handoff.Ticket, db: DB, settings: Config) -> handoff.Preview:
    return handoff.preview(db, settings, ticket)


@handoff_router.post("/approve")
def approve(request: handoff.Approval, db: DB, settings: Config) -> dict[str, str]:
    return {"instruction": handoff.approve(db, settings, request)}


@handoff_router.post("/reconcile")
def reconcile(request: handoff.Resolution, db: DB) -> handoff.State:
    return handoff.reconcile(db, request)
