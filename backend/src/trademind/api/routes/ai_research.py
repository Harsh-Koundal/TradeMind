"""Advisory-only research API."""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from trademind.ai.contracts import Decision, ResearchRequest
from trademind.ai.gateway import Gateway
from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.services.ai_research import evaluate

ai_router = APIRouter(prefix="/research", tags=["AI research"])


@ai_router.post("/ai")
def research(
    payload: ResearchRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> Decision:
    return evaluate(db, settings, cast(Gateway, request.app.state.ai_gateway), payload)
