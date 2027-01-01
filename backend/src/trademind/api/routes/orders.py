"""Single-user PAPER order lifecycle, driven by persisted market snapshots."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from trademind.api.deps import get_app_settings, get_db_session
from trademind.core.config import Settings
from trademind.domain.orders import FillView, KillSwitch, OrderRequest, OrderView
from trademind.services.orders import OrderManagementSystem

orders_router = APIRouter(prefix="/orders", tags=["paper orders"])


def get_oms(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> OrderManagementSystem:
    return OrderManagementSystem(db, settings)


OMS = Annotated[OrderManagementSystem, Depends(get_oms)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1000000)]


@orders_router.post("", status_code=201)
def submit(request: OrderRequest, oms: OMS) -> OrderView:
    return oms.submit(request)


@orders_router.get("")
def history(oms: OMS, limit: Limit = 50, offset: Offset = 0) -> list[OrderView]:
    return oms.history(limit, offset)


@orders_router.post("/process")
def process(oms: OMS) -> list[OrderView]:
    return oms.process()


@orders_router.get("/kill-switch")
def read_switch(oms: OMS) -> KillSwitch:
    return KillSwitch(enabled=oms.switch())


@orders_router.put("/kill-switch")
def update_switch(change: KillSwitch, oms: OMS) -> KillSwitch:
    return KillSwitch(enabled=oms.switch(change.enabled))


@orders_router.get("/{order_id}")
def detail(order_id: UUID, oms: OMS) -> OrderView:
    return oms.detail(order_id)


@orders_router.post("/{order_id}/cancel")
def cancel(order_id: UUID, oms: OMS) -> OrderView:
    return oms.detail(order_id, cancel=True)


@orders_router.get("/{order_id}/fills")
def fills(order_id: UUID, oms: OMS, limit: Limit = 50, offset: Offset = 0) -> list[FillView]:
    return oms.fills(order_id, limit, offset)
