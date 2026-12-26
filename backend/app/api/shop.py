"""The Twiggy Commerce API: restaurants, menus, carts, orders, live tracking, suggestions and group orders."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth import CurrentUser, Db
from app.commerce import cart, catalog, groups, history, orders, suggestions
from app.commerce.live import Watcher
from app.config import settings
from app.db import SessionLocal
from app.models import User
from app.schemas import CartResult, HistoryResult, MenuResult, OrderResult, PreviewResult, SearchResult, SuggestionResult

router = APIRouter(prefix="/api")

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(event: str, data) -> str:
    """One server-sent event. The browser's EventSource understands this format."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------- restaurants and menus


@router.get("/restaurants", tags=["catalogue"])
async def list_restaurants(
    user: CurrentUser,
    db: Db,
    query: str = "",
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: Annotated[int | None, Query(ge=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(ge=1)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    sort_by: Literal["relevance", "price", "rating", "eta"] | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchResult:
    return await catalog.search(
        db, user, query, cuisine, veg_only, max_price, min_rating, max_eta_minutes, min_spice, max_spice, None, sort_by, limit
    )


@router.get("/restaurants/{restaurant_id}/menu", tags=["catalogue"])
async def get_menu(restaurant_id: str, user: CurrentUser, db: Db, only_safe: bool = False) -> MenuResult:
    return await catalog.menu(db, user, restaurant_id, only_safe)


@router.get("/suggestions", tags=["catalogue"])
async def get_suggestions(user: CurrentUser, db: Db) -> SuggestionResult:
    return await suggestions.suggest(db, user)


# ---------------------------------------------------------------- cart


class AddIn(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=cart.MAX_QUANTITY)
    replace_cart: bool = False


class QuantityIn(BaseModel):
    quantity: int = Field(ge=0, le=cart.MAX_QUANTITY)


@router.get("/cart", tags=["cart"])
async def get_cart(user: CurrentUser, db: Db) -> CartResult:
    return await cart.view(db, user)


@router.post("/cart/items", tags=["cart"])
async def add_item(data: AddIn, user: CurrentUser, db: Db) -> CartResult:
    return await cart.add(db, user, data.dish_id, data.quantity, data.replace_cart)


@router.put("/cart/items/{dish_id}", tags=["cart"])
async def set_item(dish_id: str, data: QuantityIn, user: CurrentUser, db: Db) -> CartResult:
    return await cart.set_quantity(db, user, dish_id, data.quantity)


@router.delete("/cart", tags=["cart"])
async def empty_cart(user: CurrentUser, db: Db) -> CartResult:
    return await cart.clear(db, user)


# ---------------------------------------------------------------- orders


class PreviewIn(BaseModel):
    max_total: int | None = Field(default=None, ge=0)


class PlaceIn(BaseModel):
    confirmation_id: str


@router.post("/orders/preview", tags=["orders"])
async def preview_order(user: CurrentUser, db: Db, data: PreviewIn | None = None) -> PreviewResult:
    return await orders.preview(db, user, data.max_total if data else None)


@router.post("/orders", status_code=201, tags=["orders"])
async def place_order(data: PlaceIn, user: CurrentUser, db: Db) -> OrderResult:
    return await orders.place(db, user, data.confirmation_id)


@router.get("/orders", tags=["orders"])
async def list_orders(user: CurrentUser, db: Db) -> list[OrderResult]:
    return await orders.recent_orders(db, user)


@router.get("/orders/usuals", tags=["orders"])
async def get_usuals(user: CurrentUser, db: Db) -> HistoryResult:
    return await history.usuals(db, user)


@router.get("/orders/live", tags=["orders"])
async def live_orders(request: Request, user: CurrentUser, db: Db) -> StreamingResponse:
    """Server-sent events. Pushes the cart and every active order the moment something changes.

    A quiet tab costs nothing: it holds no database connection and asks the database nothing until wake() is called.
    """
    user_id = user.id
    await db.commit()  # give the connection back, or ten open tabs would use up the whole pool

    async def stream():
        last_cart = last_orders = None
        recent: dict[str, str] = {}
        async with Watcher(user_id) as watcher:
            while not await request.is_disconnected():
                async with SessionLocal() as session:
                    person = await session.get(User, user_id)
                    active = await orders.active_orders(session, person)
                    # Orders that just finished drop out of the active list, so send their last state once.
                    for order_id in set(recent) - {o.order_id for o in active}:
                        active.append(await orders.track(session, person, order_id))
                    summary = await cart.view(session, person)
                recent = {o.order_id: o.status for o in active if o.status not in ("DELIVERED", "CANCELLED")}
                now_orders = [o.model_dump(mode="json", exclude_none=True) for o in active]
                now_cart = summary.model_dump(mode="json", exclude_none=True)
                if [(o["order_id"], o["status"]) for o in now_orders] != last_orders:
                    last_orders = [(o["order_id"], o["status"]) for o in now_orders]
                    yield sse("orders", now_orders)
                if now_cart != last_cart:
                    last_cart = now_cart
                    yield sse("cart", now_cart)
                while not await watcher.changed(timeout=20):
                    if await request.is_disconnected():
                        return
                    yield ": still here\n\n"  # keeps proxies from closing a quiet connection

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/orders/{order_id}", tags=["orders"])
async def track_order(order_id: str, user: CurrentUser, db: Db) -> OrderResult:
    return await orders.track(db, user, order_id)


@router.post("/orders/{order_id}/cancel", tags=["orders"])
async def cancel_order(order_id: str, user: CurrentUser, db: Db) -> OrderResult:
    return await orders.cancel(db, user, order_id)


# ---------------------------------------------------------------- group orders


class StartIn(BaseModel):
    restaurant_id: str


class JoinIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=12)


FriendKey = Annotated[str | None, Header(alias="X-Friend-Key")]


@router.post("/groups", status_code=201, tags=["groups"])
async def start_group(data: StartIn, user: CurrentUser, db: Db) -> dict:
    group = await groups.start(db, user, data.restaurant_id)
    return {"code": group.code, "url": f"{settings.base_url}/g/{group.code}"}


@router.get("/groups/mine", tags=["groups"])
async def my_group(user: CurrentUser, db: Db) -> dict:
    group = await groups.current(db, user)
    if group is None:
        return {"group": None}
    return {"group": await groups.view(db, group.code), "url": f"{settings.base_url}/g/{group.code}"}


@router.post("/groups/mine/close", tags=["groups"])
async def close_group(user: CurrentUser, db: Db) -> dict:
    await groups.close(db, user)
    return {"ok": True}


@router.get("/groups/{code}", tags=["groups"])
async def see_group(code: str, db: Db, key: FriendKey = None) -> groups.GroupView:
    return await groups.view(db, code, key)


@router.post("/groups/{code}/join", status_code=201, tags=["groups"])
async def join_group(code: str, data: JoinIn, db: Db) -> dict:
    member, key = await groups.join(db, code, data.name, data.diet, data.allergens)
    return {"member": member, "key": key}


@router.put("/groups/{code}/items/{dish_id}", tags=["groups"])
async def change_group_item(code: str, dish_id: str, data: QuantityIn, db: Db, key: FriendKey = None) -> groups.GroupView:
    return await groups.change(db, code, key or "", dish_id, data.quantity)
