"""Group orders. The host shares a link. Friends open it, set their own diet and allergies, and add dishes.

A friend's dish goes straight into the host's cart, tagged with who will eat it. The safety check uses the
friend's diet and allergies, not the host's. Any change after the host's preview makes the old confirmation id
useless, so the host always confirms the cart as it really is.
"""

import hashlib
import secrets
from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce import cart
from app.commerce.catalog import dish_card, get_restaurant, is_taking_orders, restaurant_card
from app.commerce.errors import ShopError
from app.commerce.live import wake
from app.commerce.safety import Eater, clean_allergens, clean_diet
from app.models import CartItem, Dish, GroupMember, GroupOrder, Restaurant, User, now
from app.schemas import CartLine, DishCard, RestaurantCard


class Member(BaseModel):
    id: str
    name: str
    diet: str
    allergens: list[str]


class GroupView(BaseModel):
    code: str
    host_name: str
    is_open: bool
    restaurant: RestaurantCard
    members: list[Member]
    items: list[CartLine]
    total: int
    me: Member | None = None
    dishes: list[DishCard] = Field(default_factory=list, description="The menu, checked against this friend's needs")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def _open_group(db: AsyncSession, code: str) -> GroupOrder:
    group = await db.scalar(select(GroupOrder).where(GroupOrder.code == code))
    if group is None or group.expires_at <= now():
        raise ShopError("GROUP_NOT_FOUND", "This group order link has expired or does not exist. Ask your friend for a new one.", 404)
    return group


async def start(db: AsyncSession, host: User, restaurant_id: str) -> GroupOrder:
    restaurant = await get_restaurant(db, restaurant_id)
    if restaurant.city != host.profile.city:
        raise ShopError("OUT_OF_DELIVERY_AREA", f"{restaurant.name} does not deliver to {host.profile.city}.")
    if not is_taking_orders(restaurant):
        raise ShopError("RESTAURANT_CLOSED", f"{restaurant.name} is closed right now and cannot take orders.")
    lines, current = await cart.load(db, host)
    if current and current.id != restaurant.id:
        raise ShopError("DIFFERENT_RESTAURANT", f"Your cart has food from {current.name}. Empty it first, or start the group there.")
    await db.execute(update(GroupOrder).where(GroupOrder.host_id == host.id).values(is_open=False))
    group = GroupOrder(
        code=secrets.token_urlsafe(8), host_id=host.id, restaurant_id=restaurant.id, expires_at=now() + timedelta(hours=6)
    )
    db.add(group)
    await db.commit()
    return group


async def join(db: AsyncSession, code: str, name: str, diet: str, allergens: list[str]) -> tuple[Member, str]:
    """Returns the member and a private key that the friend's browser keeps."""
    group = await _open_group(db, code)
    if not group.is_open:
        raise ShopError("GROUP_CLOSED", "The host has already closed this group order.")
    chosen = clean_diet(diet)
    if chosen is None:
        raise ShopError("BAD_DIET", "Choose veg, jain, eggetarian or nonveg.", 422)
    key = secrets.token_urlsafe(24)
    member = GroupMember(
        group_id=group.id, name=" ".join(name.split())[:40] or "Friend", diet=chosen,
        allergens=clean_allergens(allergens), key_hash=_hash(key),
    )  # fmt: skip
    db.add(member)
    await db.commit()
    wake(group.host_id)
    return Member(id=member.id, name=member.name, diet=member.diet, allergens=member.allergens), key


async def _member(db: AsyncSession, group: GroupOrder, key: str | None) -> GroupMember | None:
    if not key:
        return None
    return await db.scalar(select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.key_hash == _hash(key)))


async def view(db: AsyncSession, code: str, key: str | None = None) -> GroupView:
    group = await _open_group(db, code)
    host = await db.get(User, group.host_id)
    restaurant = await db.get(Restaurant, group.restaurant_id)
    members = list(await db.scalars(select(GroupMember).where(GroupMember.group_id == group.id).order_by(GroupMember.joined_at)))
    summary = await cart.view(db, host)
    items = summary.items if summary.restaurant_id == restaurant.id else []
    me = await _member(db, group, key)
    dishes = []
    if me:
        eater = Eater(me.diet, list(me.allergens or []), me.name)
        rows = await db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id))
        dishes = sorted((dish_card(d, restaurant, host.profile, eater) for d in rows), key=lambda c: (not c.safe_for_user, -c.rating))
    to_member = lambda m: Member(id=m.id, name=m.name, diet=m.diet, allergens=m.allergens)  # noqa: E731
    return GroupView(
        code=group.code, host_name=host.name or "Your friend", is_open=group.is_open,
        restaurant=restaurant_card(restaurant, host.profile, []), members=[to_member(m) for m in members],
        items=items, total=sum(i.line_total for i in items), me=to_member(me) if me else None, dishes=dishes,
    )  # fmt: skip


async def change(db: AsyncSession, code: str, key: str, dish_id: str, quantity: int) -> GroupView:
    """A friend sets how many of a dish they want. Zero removes it. They can only touch their own dishes."""
    group = await _open_group(db, code)
    if not group.is_open:
        raise ShopError("GROUP_CLOSED", "The host has already closed this group order.")
    member = await _member(db, group, key)
    if member is None:
        raise ShopError("JOIN_FIRST", "Join the group order before adding food.", 403)
    dish = await cart.get_dish(db, dish_id)
    if dish.restaurant_id != group.restaurant_id:
        raise ShopError("DIFFERENT_RESTAURANT", "This group order is for one restaurant only.")
    host = await db.get(User, group.host_id)
    line = await db.scalar(
        select(CartItem).where(CartItem.user_id == host.id, CartItem.dish_id == dish.id, CartItem.eater_id == member.id)
    )
    if quantity <= 0:
        if line:
            await db.delete(line)
            await db.commit()
    elif line:
        line.quantity = min(quantity, 10)
        await db.commit()
    else:
        eater = Eater(member.diet, list(member.allergens or []), member.name)
        await cart.add(db, host, dish.id, min(quantity, 10), eater=eater, eater_id=member.id)
    wake(host.id)
    return await view(db, code, key)


async def close(db: AsyncSession, host: User) -> None:
    await db.execute(update(GroupOrder).where(GroupOrder.host_id == host.id).values(is_open=False))
    await db.commit()


async def current(db: AsyncSession, host: User) -> GroupOrder | None:
    return await db.scalar(
        select(GroupOrder).where(GroupOrder.host_id == host.id, GroupOrder.is_open, GroupOrder.expires_at > now())
    )
