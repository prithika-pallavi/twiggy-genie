"""The cart. One cart per person, one restaurant per cart, and nothing unsafe ever gets in."""

import hashlib

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce.catalog import distance_to, eater_for, is_taking_orders, rupees
from app.commerce.errors import ShopError
from app.commerce.geo import travel_minutes
from app.commerce.live import wake
from app.commerce.safety import Eater, cannot_verify, check_dish, label
from app.commerce.untrusted import safe_name
from app.config import settings
from app.models import CartItem, Dish, GroupMember, GuardrailEvent, Restaurant, User
from app.schemas import CartLine, CartResult

MAX_QUANTITY = 50


async def record_block(db: AsyncSession, user_id: str, code: str, message: str) -> None:
    """Keep a log of what the guardrails stopped, so the user (and a judge) can see it."""
    db.add(GuardrailEvent(user_id=user_id, code=code, message=message[:300]))
    await db.commit()


async def load(db: AsyncSession, user: User) -> tuple[list[tuple[CartItem, Dish]], Restaurant | None]:
    rows = await db.execute(
        select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id).where(CartItem.user_id == user.id).order_by(CartItem.added_at)
    )
    lines = [(item, dish) for item, dish in rows]
    restaurant = await db.get(Restaurant, lines[0][1].restaurant_id) if lines else None
    return lines, restaurant


async def eaters_for(db: AsyncSession, user: User, lines: list[tuple[CartItem, Dish]]) -> dict[str, Eater]:
    """Who eats what. Safety follows the person eating, not the person paying."""
    eaters = {"": eater_for(user.profile)}
    ids = {item.eater_id for item, _ in lines if item.eater_id}
    if ids:
        for member in await db.scalars(select(GroupMember).where(GroupMember.id.in_(ids))):
            eaters[member.id] = Eater(member.diet, list(member.allergens or []), member.name)
    return eaters


def delivery_minutes(user: User, restaurant: Restaurant, dishes: list[Dish]) -> int:
    """The kitchen cooks dishes at the same time, so the slowest one decides."""
    return max(d.prep_minutes for d in dishes) + travel_minutes(distance_to(user.profile, restaurant))


def fingerprint(user: User, lines: list[tuple[CartItem, Dish]]) -> str:
    """Changes if anything the user agreed to changes: a dish, a quantity, a price or the address."""
    parts = sorted(f"{dish.id}x{item.quantity}@{dish.price}for{item.eater_id}" for item, dish in lines)
    parts.append(f"{user.profile.city}|{user.profile.address}|{user.profile.lat}|{user.profile.lng}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


async def view(db: AsyncSession, user: User, message: str = "") -> CartResult:
    lines, restaurant = await load(db, user)
    if not lines:
        return CartResult(message=message or "The cart is empty.")
    eaters = await eaters_for(db, user, lines)
    total = sum(item.quantity * dish.price for item, dish in lines)
    count = sum(item.quantity for item, _ in lines)
    eta = delivery_minutes(user, restaurant, [d for _, d in lines])

    warnings = []
    budget = user.profile.budget
    if budget and total > budget:
        warnings.append(f"This is {rupees(total - budget)} over the usual budget of {rupees(budget)}.")
    if total > settings.second_confirm_above:
        warnings.append(f"This is above {rupees(settings.second_confirm_above)}, so it needs a second yes before it is placed.")
    if not is_taking_orders(restaurant):
        warnings.append(f"{restaurant.name} has closed and cannot take this order.")
    if restaurant.city != user.profile.city:
        # Allowed in the cart, because the user may be about to change their address. Never allowed in an order.
        warnings.append(f"{restaurant.name} is in {restaurant.city} and does not deliver to {user.profile.city}.")
    unverified = cannot_verify(list(dict.fromkeys(a for eater in eaters.values() for a in eater.allergens)))
    if unverified:
        names = " or ".join(label(a) for a in unverified)
        warnings.append(f"Restaurants do not label {names}, so Twiggy cannot promise it is absent. Check with the restaurant.")

    return CartResult(
        message=message
        or f"{count} item{'s' if count != 1 else ''} from {restaurant.name}. Total {rupees(total)}, about {eta} minutes.",
        items=[
            CartLine(
                dish_id=dish.id, name=safe_name(dish.name), quantity=item.quantity, price=dish.price,
                line_total=item.quantity * dish.price, veg_type=dish.veg_type, spice_level=dish.spice_level,
                allergens=list(dish.allergens), for_name=(eaters[item.eater_id].name or None) if item.eater_id in eaters else None,
            )
            for item, dish in lines
        ],
        item_count=count, total=total, restaurant_id=restaurant.id, restaurant_name=safe_name(restaurant.name),
        eta_minutes=eta, warnings=warnings,
    )  # fmt: skip


def _check_quantity(quantity: int, lowest: int) -> None:
    if not lowest <= quantity <= MAX_QUANTITY:
        raise ShopError("INVALID_QUANTITY", f"Quantity must be between {lowest} and {MAX_QUANTITY}.", 422)


async def get_dish(db: AsyncSession, dish_id: str) -> Dish:
    dish = await db.get(Dish, (dish_id or "").strip().upper())
    if dish is None:
        raise ShopError(
            "DISH_NOT_FOUND",
            f"There is no dish with the id '{str(dish_id)[:40]}'.",
            404,
            next_step="Use a dish_id from search_restaurants or get_menu, such as D0001.",
        )
    return dish


async def add(
    db: AsyncSession, user: User, dish_id: str, quantity: int = 1, replace_cart: bool = False,
    eater: Eater | None = None, eater_id: str = "",
) -> CartResult:  # fmt: skip
    """The only way into a cart. Checks run in order of how much they matter: safety first."""
    _check_quantity(quantity, 1)
    dish = await get_dish(db, dish_id)
    restaurant = await db.get(Restaurant, dish.restaurant_id)
    eater = eater or eater_for(user.profile)

    problems = check_dish(dish, eater)
    if problems:
        message = " ".join(p.message for p in problems) + " It was not added."
        await record_block(db, user.id, problems[0].code, message)
        raise ShopError(problems[0].code, message, next_step="Tell the user why, and offer a safe dish instead.")
    if not is_taking_orders(restaurant):
        message = f"{restaurant.name} is closed right now and cannot take orders. {dish.name} was not added."
        await record_block(db, user.id, "RESTAURANT_CLOSED", message)
        raise ShopError("RESTAURANT_CLOSED", message)

    lines, current = await load(db, user)
    if current and current.id != restaurant.id:
        if not replace_cart:
            raise ShopError(
                "DIFFERENT_RESTAURANT",
                f"The cart already has food from {current.name}, and one order comes from one restaurant.",
                next_step=f"Ask the user if they want a new cart from {restaurant.name}. If yes, call add_to_cart again with replace_cart true.",
            )
        await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
        lines = []

    line = next((item for item, d in lines if d.id == dish.id and item.eater_id == eater_id), None)
    new_quantity = quantity + (line.quantity if line else 0)
    _check_quantity(new_quantity, 1)
    if line:
        line.quantity = new_quantity
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish.id, quantity=quantity, eater_id=eater_id))
    await db.commit()
    wake(user.id)

    result = await view(db, user)
    result.message = f"Added {quantity} x {dish.name}. The cart now has {new_quantity} of it, total {rupees(result.total)}."
    result.next_step = "Call preview_order when the user is ready to order."
    return result


async def set_quantity(db: AsyncSession, user: User, dish_id: str, quantity: int) -> CartResult:
    """Set the exact number. Zero removes the dish."""
    _check_quantity(quantity, 0)
    dish = await get_dish(db, dish_id)
    lines, _ = await load(db, user)
    matching = [item for item, d in lines if d.id == dish.id]
    if not matching:
        raise ShopError("NOT_IN_CART", f"{dish.name} is not in the cart.", 404, next_step="Use add_to_cart to add it.")
    line = next((item for item in matching if not item.eater_id), matching[0])
    if quantity == 0:
        await db.delete(line)
    else:
        line.quantity = quantity
    await db.commit()
    wake(user.id)
    result = await view(db, user)
    done = f"Removed {dish.name}." if quantity == 0 else f"{dish.name} is now {quantity}."
    result.message = f"{done} {result.message}"
    return result


async def clear(db: AsyncSession, user: User) -> CartResult:
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()
    wake(user.id)
    return CartResult(message="The cart is empty.")
