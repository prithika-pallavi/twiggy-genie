"""Many people at once. Every test here failed before the connection handling was fixed."""

import asyncio

from app import auth
from app.api.shop import live_orders
from app.commerce import cart, catalog
from app.db import SessionLocal, engine
from app.schemas import ProfileIn


class OpenTab:
    """Stands in for a browser tab that stays open."""

    async def is_disconnected(self) -> bool:
        return False


async def everything_returned() -> bool:
    """The order simulator of other tests may borrow a connection for a moment, so look more than once."""
    for _ in range(100):
        if engine.pool.checkedout() == 0:
            return True
        await asyncio.sleep(0.02)
    return False


async def test_thirty_people_ordering_at_once(new_person):
    """A chat used to keep its connection while its tools waited for another one. A dozen people blocked everybody."""
    people = [await new_person() for _ in range(30)]
    answers = await asyncio.wait_for(asyncio.gather(*(p.say("masala dosa") for p in people)), timeout=25)
    assert all("Shall I order it?" in a["text"] for a in answers)
    orders = await asyncio.wait_for(asyncio.gather(*(p.say("yes") for p in people)), timeout=25)
    assert all("Ordered." in a["text"] for a in orders)


async def test_an_open_tab_holds_no_database_connection():
    tabs = []
    for _ in range(25):  # more tabs than the pool has connections
        async with SessionLocal() as db:
            user = await auth.create_user(db, ProfileIn(diet="veg", city="Pune"))
            await db.refresh(user)  # reading keeps a connection until somebody gives it back
            stream = (await live_orders(OpenTab(), user, db)).body_iterator
            assert "event: orders" in await anext(stream) and "event: cart" in await anext(stream)
            tabs.append((user, stream))
            assert await everything_returned()

    user, stream = tabs[0]
    async with SessionLocal() as db:
        await cart.add(db, user, "D0101")
    assert "D0101" in await asyncio.wait_for(anext(stream), timeout=5)  # and it still hears about changes at once
    for _, stream in tabs:
        await stream.aclose()


async def test_search_remembers_the_menu_but_never_the_person(new_person):
    """The catalogue is shared between requests, so nothing about one person may stick to it."""
    catalog._shelf.clear()
    nuts, plain = await new_person(allergens=["peanut", "dairy"], diet="veg", city="Mumbai"), await new_person(diet="nonveg", city="Mumbai")
    assert (await plain.tool("search_restaurants", query="vada pav"))["results"]
    careful = await nuts.tool("search_restaurants", query="vada pav")
    assert not careful["results"] and "peanuts" in careful["message"]
    assert (await plain.tool("search_restaurants", query="chicken"))["results"]
