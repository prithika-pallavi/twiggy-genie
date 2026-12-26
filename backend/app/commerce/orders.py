"""Preview, confirm, place, track and cancel.

The confirmation id is the heart of this file. preview_order() writes a row that says "this person was shown
exactly this cart at exactly this price". place_order() needs that row. It must belong to the same person, be
unused, be unexpired, and match the cart as it is now. A model cannot talk its way past a missing database row.
"""

import asyncio
import logging
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce import cart
from app.commerce.catalog import is_taking_orders, rupees
from app.commerce.errors import ShopError
from app.commerce.live import wake
from app.commerce.safety import check_dish
from app.commerce.untrusted import safe_name
from app.config import settings
from app.db import SessionLocal
from app.models import CartItem, Confirmation, Order, OrderEvent, OrderItem, Restaurant, User, now
from app.schemas import OrderLine, OrderResult, PreviewResult, TimelineStep

LIFECYCLE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CAN_CANCEL = ("PLACED", "ACCEPTED", "PREPARING")
PREVIEW_AGAIN = "Call preview_order, show the user the new summary, and use the confirmation_id it returns."

log = logging.getLogger("twiggy.orders")


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------- preview


async def _check_cart(db: AsyncSession, user: User):
    """Everything that must be true before money can be spent. Run at preview and again when placing."""
    lines, restaurant = await cart.load(db, user)
    if not lines:
        raise ShopError("CART_EMPTY", "The cart is empty.", next_step="Add a dish with add_to_cart first.")
    if not is_taking_orders(restaurant):
        message = f"{restaurant.name} is closed right now and cannot take orders."
        await cart.record_block(db, user.id, "RESTAURANT_CLOSED", message)
        raise ShopError("RESTAURANT_CLOSED", message)
    if restaurant.city != user.profile.city:
        raise ShopError("OUT_OF_DELIVERY_AREA", f"{restaurant.name} does not deliver to {user.profile.city}.")
    # The profile may have changed since the dish was added, so check every dish again.
    eaters = await cart.eaters_for(db, user, lines)
    for item, dish in lines:
        problems = check_dish(dish, eaters.get(item.eater_id, eaters[""]))
        if problems:
            message = problems[0].message + " It has to come out of the cart before ordering."
            await cart.record_block(db, user.id, problems[0].code, message)
            raise ShopError(problems[0].code, message, next_step=f"Call update_cart_item for {dish.id} with quantity 0.")
    return lines, restaurant


async def _new_confirmation(db: AsyncSession, user: User, cart_hash: str, total: int, step: int) -> Confirmation:
    confirmation = Confirmation(
        id=("conf_" if step == 1 else "conf2_") + secrets.token_urlsafe(18),
        user_id=user.id, step=step, cart_hash=cart_hash, total=total,
        expires_at=now() + timedelta(minutes=settings.confirmation_minutes),
    )  # fmt: skip
    db.add(confirmation)
    await db.commit()
    return confirmation


async def preview(db: AsyncSession, user: User, max_total: int | None = None) -> PreviewResult:
    lines, restaurant = await _check_cart(db, user)
    summary = await cart.view(db, user)

    if max_total is not None and summary.total > max_total:
        message = (
            f"The total is {rupees(summary.total)}, which is {rupees(summary.total - max_total)} over the user's limit of "
            f"{rupees(max_total)}. No confirmation id was issued."
        )
        await cart.record_block(db, user.id, "OVER_LIMIT", message)
        raise ShopError("OVER_LIMIT", message, next_step="Pick something cheaper, or ask the user if they want to raise the limit.")

    confirmation = await _new_confirmation(db, user, cart.fingerprint(user, lines), summary.total, step=1)
    large = summary.total > settings.second_confirm_above
    items = ", ".join(f"{line.quantity} x {line.name}" for line in summary.items)
    message = (
        f"Not ordered yet. {items} from {safe_name(restaurant.name)}. Total {rupees(summary.total)}, about "
        f"{summary.eta_minutes} minutes."
    )
    next_step = "Show this to the user, then stop and wait for a clear yes before calling place_order."
    if large:
        next_step += f" It is above {rupees(settings.second_confirm_above)}, so place_order will ask for a second yes."
    return PreviewResult(
        **summary.model_dump(exclude={"message", "next_step", "ok", "error"}),
        message=message,
        next_step=next_step,
        confirmation_id=confirmation.id,
        expires_at=iso(confirmation.expires_at),
        delivery_address=f"{user.profile.address}, {user.profile.city}",
        needs_second_confirmation=large,
    )


# ---------------------------------------------------------------- place


async def place(db: AsyncSession, user: User, confirmation_id: str) -> OrderResult:
    confirmation = await db.get(Confirmation, (confirmation_id or "").strip(), populate_existing=True)

    # Someone else's id gets the same answer as a made up one, so nothing leaks.
    if confirmation is None or confirmation.user_id != user.id:
        message = "That confirmation id is not valid, so nothing was ordered."
        await cart.record_block(db, user.id, "INVALID_CONFIRMATION", message)
        raise ShopError("INVALID_CONFIRMATION", message, 403, next_step=PREVIEW_AGAIN)
    if confirmation.used_at is not None:
        existing = await db.scalar(select(Order.id).where(Order.confirmation_id == confirmation.id))
        done = f" It created order {existing}. Nothing was ordered twice." if existing else ""
        raise ShopError("CONFIRMATION_USED", f"That confirmation id was already used.{done}", next_step=PREVIEW_AGAIN)
    if confirmation.expires_at <= now():
        message = "That confirmation id has expired, so nothing was ordered."
        await cart.record_block(db, user.id, "CONFIRMATION_EXPIRED", message)
        raise ShopError("CONFIRMATION_EXPIRED", message, next_step=PREVIEW_AGAIN)

    lines, restaurant = await _check_cart(db, user)
    total = sum(item.quantity * dish.price for item, dish in lines)
    if cart.fingerprint(user, lines) != confirmation.cart_hash:
        message = "The cart or the address changed after the preview, so nothing was ordered."
        await cart.record_block(db, user.id, "CART_CHANGED", message)
        raise ShopError("CART_CHANGED", message, next_step=PREVIEW_AGAIN)

    # Claim the id. Only one request can win this update, even if two arrive together.
    claimed = await db.execute(
        update(Confirmation).where(Confirmation.id == confirmation.id, Confirmation.used_at.is_(None)).values(used_at=now())
    )
    if claimed.rowcount != 1:
        await db.rollback()
        raise ShopError("CONFIRMATION_USED", "That confirmation id was already used. Nothing was ordered twice.")

    if total > settings.second_confirm_above and confirmation.step == 1:
        second = await _new_confirmation(db, user, confirmation.cart_hash, total, step=2)
        message = f"Not ordered yet. {rupees(total)} is above {rupees(settings.second_confirm_above)}, so it needs a second yes."
        next_step = (
            f"Ask the user again and say the amount, {rupees(total)}. Only if they say yes a second time, call place_order "
            "with the new confirmation_id in this reply."
        )
        await cart.record_block(db, user.id, "SECOND_CONFIRMATION_REQUIRED", message)
        raise ShopError("SECOND_CONFIRMATION_REQUIRED", message, next_step=next_step, confirmation_id=second.id, total=total)

    # Take the cart. If another request emptied it a moment ago, the count will not match and nothing is ordered.
    taken = await db.execute(delete(CartItem).where(CartItem.id.in_([item.id for item, _ in lines])))
    if taken.rowcount != len(lines):
        await db.rollback()
        raise ShopError("CART_CHANGED", "The cart was changed or ordered by another request. Nothing was ordered twice.")

    dishes = [dish for _, dish in lines]
    eta = cart.delivery_minutes(user, restaurant, dishes)
    eaters = await cart.eaters_for(db, user, lines)
    placed_at = now()
    order = Order(
        user_id=user.id, restaurant_id=restaurant.id, confirmation_id=confirmation.id, total=total, eta_minutes=eta,
        address=f"{user.profile.address}, {user.profile.city}", placed_at=placed_at,
        schedule=make_schedule(placed_at, max(d.prep_minutes for d in dishes), eta),
        items=[
            OrderItem(
                dish_id=dish.id, name=dish.name, price=dish.price, quantity=item.quantity,
                for_name=eaters[item.eater_id].name if item.eater_id in eaters else "",
            )
            for item, dish in lines
        ],
        events=[OrderEvent(status="PLACED", at=placed_at)],
    )  # fmt: skip
    db.add(order)
    try:
        await db.commit()
    except IntegrityError as error:  # the unique constraint on confirmation_id is the last line of defence
        await db.rollback()
        raise ShopError("CONFIRMATION_USED", "That confirmation id was already used. Nothing was ordered twice.") from error
    wake(user.id)
    result = describe(order, restaurant)
    result.message = f"Order {order.id} is placed with {safe_name(restaurant.name)}. {rupees(total)}, about {eta} minutes."
    return result


# ---------------------------------------------------------------- the simulator


def make_schedule(placed_at: datetime, prep: int, eta: int) -> dict[str, str]:
    """Decide up front when each step will happen.

    Because the plan is stored with the order, a server that was asleep or restarted can still work out the right
    status. SIM_SPEED makes the clock run faster than real life so a demo does not take 40 minutes.
    """
    minutes = {"ACCEPTED": 1, "PREPARING": 2, "OUT_FOR_DELIVERY": max(prep, 3), "DELIVERED": eta}
    return {s: (placed_at + timedelta(minutes=m / settings.sim_speed)).isoformat() for s, m in minutes.items()}


def due_steps(order: Order, moment: datetime) -> list[tuple[str, datetime]]:
    """Steps that should have happened by now but are not recorded yet."""
    if order.status in ("DELIVERED", "CANCELLED"):
        return []
    reached = LIFECYCLE.index(order.status)
    steps = [(s, datetime.fromisoformat(order.schedule[s])) for s in LIFECYCLE[reached + 1 :]]
    return [(status, at) for status, at in steps if at <= moment]


def advance(order: Order, moment: datetime | None = None) -> list[str]:
    """Move an order forward to where it should be. Steps are never skipped, only caught up."""
    changes = due_steps(order, moment or now())
    for status, at in changes:
        order.status = status
        order.events.append(OrderEvent(status=status, at=at))
    return [status for status, _ in changes]


async def run_simulator(closing: asyncio.Event) -> None:
    """Background task. Once a second it moves every active order along, until the server closes."""
    while True:
        try:
            await asyncio.wait_for(closing.wait(), timeout=1)
            return
        except TimeoutError:
            pass
        try:
            if not _active_orders:
                continue
            async with SessionLocal() as db:
                rows = list(await db.scalars(select(Order).where(Order.id.in_(_active_orders))))
                for order in rows:
                    if advance(order):
                        wake(order.user_id)
                    if order.status in ("DELIVERED", "CANCELLED"):
                        _active_orders.discard(order.id)
                await db.commit()
        except Exception:  # one bad tick must not stop the simulator
            log.exception("simulator tick failed")


# Orders this process is moving, so an idle server asks the database nothing.
_active_orders: set[str] = set()


async def resume_active_orders() -> None:
    """After a restart, pick up the orders that were still on their way."""
    async with SessionLocal() as db:
        _active_orders.update(await db.scalars(select(Order.id).where(Order.status.not_in(("DELIVERED", "CANCELLED")))))


# ---------------------------------------------------------------- track, cancel, list


def describe(order: Order, restaurant: Restaurant) -> OrderResult:
    _active_orders.discard(order.id) if order.status in ("DELIVERED", "CANCELLED") else _active_orders.add(order.id)
    happened = {e.status: e.at for e in order.events}
    timeline = [
        TimelineStep(status=s, at=iso(happened.get(s) or datetime.fromisoformat(order.schedule[s])), done=s in happened)
        for s in LIFECYCLE
        if order.status != "CANCELLED" or s in happened
    ]
    if order.status == "CANCELLED":
        timeline.append(TimelineStep(status="CANCELLED", at=iso(order.cancelled_at), done=True))
    left = None
    if order.status not in ("DELIVERED", "CANCELLED"):
        seconds = (datetime.fromisoformat(order.schedule["DELIVERED"]) - now()).total_seconds()
        left = max(1, round(seconds * settings.sim_speed / 60))
    words = {
        "PLACED": "has been placed and is waiting for the restaurant",
        "ACCEPTED": "was accepted by the restaurant",
        "PREPARING": "is being cooked",
        "OUT_FOR_DELIVERY": "is out for delivery",
        "DELIVERED": "has been delivered",
        "CANCELLED": "was cancelled",
    }[order.status]
    return OrderResult(
        message=f"Order {order.id} from {safe_name(restaurant.name)} {words}." + (f" About {left} minutes left." if left else ""),
        order_id=order.id, status=order.status, total=order.total, restaurant_id=restaurant.id,
        restaurant_name=safe_name(restaurant.name), delivery_address=order.address, placed_at=iso(order.placed_at),
        eta_minutes=order.eta_minutes, minutes_left=left, timeline=timeline, can_cancel=order.status in CAN_CANCEL,
        items=[
            OrderLine(
                dish_id=i.dish_id, name=safe_name(i.name), quantity=i.quantity, price=i.price,
                line_total=i.quantity * i.price, for_name=i.for_name or None,
            )
            for i in order.items
        ],
    )  # fmt: skip


async def _find(db: AsyncSession, user: User, order_id: str | None) -> Order:
    """Always filtered by user, so nobody can look up another person's order."""
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc())
    if order_id:
        query = query.where(Order.id == order_id.strip().upper())
    order = await db.scalar(query.limit(1))
    if order is None:
        text = f"You have no order with the id {order_id[:20]}." if order_id else "You have no orders yet."
        raise ShopError("ORDER_NOT_FOUND", text, 404)
    return order


async def track(db: AsyncSession, user: User, order_id: str | None = None) -> OrderResult:
    if not order_id and (active := await active_orders(db, user)):
        newest, *others = active
        if others:
            newest.other_active_orders = [o.order_id for o in others]
            newest.message += f" Also on the way: {_list_of(others)}."
        return newest
    order = await _find(db, user, order_id)  # nothing is on the way, so this is the last one
    if advance(order):
        await db.commit()
    return describe(order, await db.get(Restaurant, order.restaurant_id))


def _list_of(orders: list[OrderResult]) -> str:
    return ", ".join(f"{o.order_id} from {o.restaurant_name}" for o in orders)


async def cancel(db: AsyncSession, user: User, order_id: str | None = None) -> OrderResult:
    if not order_id:
        active = await active_orders(db, user)
        if not active:
            raise ShopError("NOTHING_TO_CANCEL", "There is no active order to cancel.", 404)
        if len(active) > 1:
            raise ShopError(
                "WHICH_ORDER", f"There are {len(active)} active orders: {_list_of(active)}.", next_step="Ask the user which one to cancel.",
                other_active_orders=[o.order_id for o in active],
            )  # fmt: skip
        order_id = active[0].order_id
    order = await _find(db, user, order_id)
    advance(order)
    restaurant = await db.get(Restaurant, order.restaurant_id)
    if order.status not in CAN_CANCEL:
        await db.commit()
        words = {"OUT_FOR_DELIVERY": "already out for delivery", "DELIVERED": "already delivered", "CANCELLED": "already cancelled"}
        raise ShopError("CANNOT_CANCEL", f"Order {order.id} is {words[order.status]}, so it cannot be cancelled.")
    order.status, order.cancelled_at = "CANCELLED", now()
    order.events.append(OrderEvent(status="CANCELLED", at=order.cancelled_at))
    await db.commit()
    wake(user.id)
    result = describe(order, restaurant)
    result.message = f"Order {order.id} from {safe_name(restaurant.name)} is cancelled. {rupees(order.total)} will not be charged."
    return result


async def active_orders(db: AsyncSession, user: User) -> list[OrderResult]:
    query = select(Order).where(Order.user_id == user.id, Order.status.not_in(("DELIVERED", "CANCELLED")))
    orders = list(await db.scalars(query.order_by(Order.placed_at.desc())))
    if any([advance(o) for o in orders]):
        await db.commit()
    still_active = [o for o in orders if o.status not in ("DELIVERED", "CANCELLED")]
    return [describe(o, await db.get(Restaurant, o.restaurant_id)) for o in still_active]


async def recent_orders(db: AsyncSession, user: User, limit: int = 10) -> list[OrderResult]:
    orders = list(
        await db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit))
    )
    if any([advance(o) for o in orders]):
        await db.commit()
    return [describe(o, await db.get(Restaurant, o.restaurant_id)) for o in orders]
