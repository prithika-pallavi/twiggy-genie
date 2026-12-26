"""What this person usually orders. Powers "the usual" in chat and the get_usuals tool."""

from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce.catalog import eater_for, is_taking_orders
from app.commerce.orders import advance, iso
from app.commerce.safety import check_dish
from app.commerce.untrusted import safe_name
from app.models import Dish, Order, Restaurant, User
from app.schemas import HistoryResult, PastOrder, UsualDish


async def usuals(db: AsyncSession, user: User, limit: int = 3) -> HistoryResult:
    """Counted from real past orders, never guessed. Cancelled orders and friends' dishes do not count."""
    orders = list(await db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(50)))
    if not orders:
        return HistoryResult(message="No past orders yet, so there is no usual to suggest.")
    if any([advance(o) for o in orders]):
        await db.commit()

    times: Counter[str] = Counter()
    quantities: dict[str, Counter[int]] = defaultdict(Counter)
    for order in orders:
        if order.status == "CANCELLED":
            continue
        for item in order.items:
            if not item.for_name:
                times[item.dish_id] += 1
                quantities[item.dish_id][item.quantity] += 1

    result = HistoryResult()
    for dish_id, count in times.most_common(limit):
        dish = await db.get(Dish, dish_id)
        restaurant = await db.get(Restaurant, dish.restaurant_id)
        # A favourite can stop being safe. If the user has added an allergy since, say so.
        problems = check_dish(dish, eater_for(user.profile))
        note = problems[0].message if problems else None
        if not note and not is_taking_orders(restaurant):
            note = f"{restaurant.name} is closed right now."
        if not note and restaurant.city != user.profile.city:
            note = f"{restaurant.name} does not deliver to {user.profile.city}."
        result.usuals.append(
            UsualDish(
                dish_id=dish.id, name=safe_name(dish.name), restaurant_id=restaurant.id,
                restaurant_name=safe_name(restaurant.name), price=dish.price, times_ordered=count,
                usual_quantity=quantities[dish_id].most_common(1)[0][0], can_order_now=note is None, note=note,
            )
        )  # fmt: skip

    for order in orders[:5]:
        restaurant = await db.get(Restaurant, order.restaurant_id)
        result.recent_orders.append(
            PastOrder(
                order_id=order.id, status=order.status, placed_at=iso(order.placed_at), total=order.total,
                restaurant_name=safe_name(restaurant.name), items=[f"{i.quantity} x {safe_name(i.name)}" for i in order.items],
            )
        )  # fmt: skip
    if result.usuals:
        top = result.usuals[0]
        result.message = f"Ordered most often: {top.name} from {top.restaurant_name}, {top.times_ordered} times."
        if top.note:
            result.message += f" {top.note}"
    else:
        result.message = "Past orders were all cancelled, so there is no usual to suggest."
    return result
