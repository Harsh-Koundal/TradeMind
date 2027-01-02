"""WebSocket live stream pushing non-sensitive PAPER dashboard snapshots."""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from trademind.automation.service import AutomationService
from trademind.core.config import Settings
from trademind.db.models import PaperOrderRecord
from trademind.services import portfolio
from trademind.services.market_data import MarketDataService
from trademind.services.orders import ACTIVE as ACTIVE_ORDER_STATUSES

logger = logging.getLogger(__name__)

ws_router = APIRouter(prefix="/ws", tags=["websocket"])

DEFAULT_PUSH_INTERVAL_SECONDS = 5.0


def build_live_snapshot(app_state: Any) -> dict[str, Any]:
    """Assemble a JSON-serializable live snapshot using app-scoped services."""
    settings = cast(Settings, app_state.settings)
    factory = cast(sessionmaker[Session], app_state.session_factory)
    automation = cast(AutomationService, app_state.automation_service)
    market_data = cast(MarketDataService, app_state.market_data_service)

    auto_status = automation.get_status()
    with factory() as db:
        port = portfolio.snapshot(db, settings)
        active_orders = int(
            db.scalar(
                select(func.count())
                .select_from(PaperOrderRecord)
                .where(PaperOrderRecord.status.in_(ACTIVE_ORDER_STATUSES))
            )
            or 0
        )
        quote_rows = market_data.get_latest_quotes(
            db,
            exchange=settings.MARKET_DATA_DEFAULT_EXCHANGE,
            limit=25,
        )
        quotes = [
            {
                "symbol": inst.symbol,
                "exchange": inst.exchange,
                "provider": q.provider,
                "ltp": str(q.ltp),
                "net_change": str(q.net_change) if q.net_change is not None else None,
                "percent_change": str(q.percent_change) if q.percent_change is not None else None,
                "volume": q.volume,
                "source_timestamp": (
                    q.source_timestamp.isoformat() if q.source_timestamp else None
                ),
                "fetched_at": q.fetched_at.isoformat(),
                "is_stale": is_stale,
                "freshness_reason": reason,
            }
            for inst, q, is_stale, reason in quote_rows
        ]

    return {
        "type": "snapshot",
        "timestamp": datetime.now(UTC).isoformat(),
        "execution_mode": "PAPER",
        "market_data_provider": settings.MARKET_DATA_PROVIDER.value,
        "is_demo_data": settings.MARKET_DATA_PROVIDER.value == "fixture",
        "automation": auto_status.model_dump(mode="json"),
        "portfolio": port.model_dump(mode="json"),
        "active_orders_count": active_orders,
        "quotes": quotes,
    }


@ws_router.websocket("/stream")
async def dashboard_stream(websocket: WebSocket) -> None:
    """Push periodic PAPER dashboard snapshots; accept 'refresh' text messages."""
    await websocket.accept()
    app_state = websocket.app.state
    try:
        while True:
            snapshot = await asyncio.to_thread(build_live_snapshot, app_state)
            await websocket.send_json(snapshot)
            try:
                msg = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=DEFAULT_PUSH_INTERVAL_SECONDS,
                )
                if msg.strip().lower() == "close":
                    await websocket.close()
                    return
            except TimeoutError:
                continue
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("WebSocket dashboard stream terminated unexpectedly")
        with suppress(Exception):
            await websocket.close(code=1011)
