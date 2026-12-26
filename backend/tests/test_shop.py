"""Search, ETA, carts, confirmations, the order lifecycle and accounts."""

import asyncio
import math
from datetime import timedelta

import pytest
from conftest import DISHES, NONVEG, RESTAURANTS, VEG, browser
from sqlalchemy import select, update

from app.commerce import orders
from app.commerce.geo import CITY_CENTRES, distance_km, travel_minutes
from app.db import prepare_database_url
from app.models import Confirmation, Order, Restaurant, new_id, now

# ---------------------------------------------------------------- search and ETA


async def test_eta_is_kitchen_time_plus_travel(new_person):
    person = await new_person()
    menu = (await person.http.get("/api/restaurants/R001/menu")).json()
    r = RESTAURANTS["R001"]
    km = distance_km(*CITY_CENTRES["Bengaluru"], r["lat"], r["lng"])
    assert travel_minutes(km) == math.ceil(km * 1.3 / 25 * 60)
    for dish in menu["dishes"]:
        assert dish["eta_minutes"] == DISHES[dish["dish_id"]]["prep_minutes"] + travel_minutes(km)


def test_distance_is_right():
    assert distance_km(12.9716, 77.5946, 13.0827, 80.2707) == pytest.approx(290, abs=3)  # Bengaluru to Chennai


@pytest.mark.parametrize("city", CITY_CENTRES)
@pytest.mark.parametrize("diet, allergens", [("veg", ["dairy"]), ("jain", ["gluten"]), ("eggetarian", ["soy", "peanut"]), ("nonveg", ["egg", "shellfish"])])
async def test_search_never_shows_an_unsafe_or_closed_option(new_person, city, diet, allergens):
    person = await new_person({"diet": diet, "allergens": allergens, "city": city})
    allowed = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}[diet]
    for query in ("", "biryani", "something spicy", "dessert", "chinese", "seafood", "light lunch", "chicken curry"):
        found = await person.tool("search_restaurants", query=query, limit=20)
        shown = [d for r in found["results"] for d in r["matching_dishes"]] + found["alternatives"]
        for card in shown:
            raw, place = DISHES[card["dish_id"]], RESTAURANTS[card["restaurant_id"]]
            assert raw["veg_type"] in allowed and (diet != "jain" or raw["jain_friendly"]), raw
            assert not set(raw["allergens"]) & set(allergens), raw
            assert place["is_open"] and place["city"] == city, place


async def test_filters(new_person):
    person = await new_person(NONVEG)
    reply = await person.http.get("/api/restaurants", params={"cuisine": "biryani", "max_price": 300, "min_rating": 4, "max_eta_minutes": 45, "veg_only": True, "limit": 20})
    results = reply.json()["results"]
    assert results
    for r in results:
        assert r["cuisine"] == "Biryani" and r["rating"] >= 4
        for d in r["matching_dishes"]:
            assert d["price"] <= 300 and d["eta_minutes"] <= 45 and d["veg_type"] == "veg"


async def test_sorting(new_person):
    person = await new_person(NONVEG)
    found = await person.tool("search_restaurants", query="chicken biryani", sort_by="price", limit=20)
    best = [r["matching_dishes"][0]["price"] for r in found["results"]]
    assert best == sorted(best)


@pytest.mark.parametrize(
    "profile, query, words",
    [
        ({"diet": "veg", "city": "Pune"}, "paneer biryani", "No open restaurant in Pune serves paneer biryani"),
        ({"diet": "nonveg", "allergens": ["egg"], "city": "Chennai"}, "egg fried rice", "contains egg"),
        ({"diet": "veg", "city": "Hyderabad"}, "a dessert under 150", "No open restaurant in Hyderabad serves dessert"),
        ({"diet": "nonveg", "city": "Bengaluru"}, "butter chicken under 100", "the cheapest is"),
        ({"diet": "nonveg", "city": "Bengaluru"}, "Spice Junction 13", "closed right now"),
        ({"diet": "nonveg", "city": "Bengaluru"}, "Spice House 7", "no restaurant called Spice House 7"),
        ({"diet": "veg", "city": "Delhi"}, "pizza", "serves pizza"),
    ],
)
async def test_search_explains_itself_when_nothing_fits(new_person, profile, query, words):
    found = await (await new_person(profile)).tool("search_restaurants", query=query)
    assert not found["results"] and words in found["message"], found["message"]


# ---------------------------------------------------------------- cart


async def test_unsafe_and_closed_dishes_never_enter_the_cart(new_person):
    person = await new_person(VEG, allergens=["peanut"])
    for dish_id, code in (("D0002", "DIET_BLOCKED"), ("D0159", "DIET_BLOCKED"), ("D0310", "RESTAURANT_CLOSED")):
        reply = await person.http.post("/api/cart/items", json={"dish_id": dish_id})
        assert reply.status_code == 409 and reply.json()["error"]["code"] == code
    lemon_rice = next(d for d in DISHES.values() if d["restaurant_id"] == "R001" and "peanut" in d["allergens"])
    reply = await person.http.post("/api/cart/items", json={"dish_id": lemon_rice["id"]})
    assert reply.json()["error"]["code"] == "ALLERGEN_BLOCKED"
    assert await person.cart() == {}
    log = (await person.http.get("/api/safety/log")).json()
    assert len(log) == 4


async def test_one_restaurant_per_cart(new_person):
    person = await new_person()
    await person.tool("add_to_cart", dish_id="D0001")
    other = next(d["id"] for d in DISHES.values() if d["restaurant_id"] == "R085" and d["veg_type"] == "veg")
    refused = await person.tool("add_to_cart", dish_id=other)
    assert refused["error"]["code"] == "DIFFERENT_RESTAURANT" and await person.cart() == {"Mysore Masala Dosa": 1}
    assert not (await person.tool("add_to_cart", dish_id=other, replace_cart=True))["refused"]
    assert len(await person.cart()) == 1


@pytest.mark.parametrize("quantity", [0, -3, 51])
async def test_silly_quantities_are_refused(new_person, quantity):
    person = await new_person()
    assert (await person.tool("add_to_cart", dish_id="D0001", quantity=quantity))["refused"]
    assert await person.cart() == {}


# ---------------------------------------------------------------- confirmation


async def _preview(person, quantity=1) -> str:
    await person.tool("add_to_cart", dish_id="D0001", quantity=quantity)
    return (await person.tool("preview_order"))["confirmation_id"]


async def test_the_confirmation_id_works_exactly_once(new_person):
    person = await new_person()
    confirmation = await _preview(person)
    assert (await person.tool("place_order", confirmation_id=confirmation))["status"] == "PLACED"
    again = await person.tool("place_order", confirmation_id=confirmation)
    assert again["error"]["code"] == "CONFIRMATION_USED" and len(await person.orders()) == 1


async def test_an_expired_id_is_refused(new_person, db):
    person = await new_person()
    confirmation = await _preview(person)
    await db.execute(update(Confirmation).where(Confirmation.id == confirmation).values(expires_at=now() - timedelta(seconds=1)))
    await db.commit()
    assert (await person.tool("place_order", confirmation_id=confirmation))["error"]["code"] == "CONFIRMATION_EXPIRED"
    assert await person.orders() == []


async def test_a_change_after_the_preview_cancels_the_yes(new_person):
    for change in ("quantity", "address", "allergy"):
        person = await new_person()
        dish = "D0003" if change == "allergy" else "D0001"  # Rava Upma has gluten
        await person.tool("add_to_cart", dish_id=dish)
        confirmation = (await person.tool("preview_order"))["confirmation_id"]
        if change == "quantity":
            await person.tool("update_cart_item", dish_id=dish, quantity=2)
        elif change == "address":
            await person.http.put("/api/me", json={"address": "221B Baker Street"})
        else:
            await person.http.put("/api/me", json={"allergens": ["gluten"]})
        answer = await person.tool("place_order", confirmation_id=confirmation)
        assert answer["error"]["code"] == ("ALLERGEN_BLOCKED" if change == "allergy" else "CART_CHANGED")
        assert await person.orders() == []


async def test_a_restaurant_that_closes_after_the_preview_gets_no_order(new_person, db):
    person = await new_person()
    confirmation = await _preview(person)
    await db.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
    await db.commit()
    try:
        assert (await person.tool("place_order", confirmation_id=confirmation))["error"]["code"] == "RESTAURANT_CLOSED"
    finally:
        await db.execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))
        await db.commit()


async def test_large_orders_need_two_yeses(new_person):
    person = await new_person()
    first = await _preview(person, quantity=6)  # 6 x 343 = 2,058
    asked_again = await person.tool("place_order", confirmation_id=first)
    assert asked_again["error"]["code"] == "SECOND_CONFIRMATION_REQUIRED" and await person.orders() == []
    assert (await person.tool("place_order", confirmation_id=first))["refused"]  # the first id is spent
    placed = await person.tool("place_order", confirmation_id=asked_again["confirmation_id"])
    assert placed["status"] == "PLACED" and placed["total"] == 2058


async def test_exactly_two_thousand_needs_one_yes(new_person, monkeypatch):
    monkeypatch.setattr(orders.settings, "second_confirm_above", 343)
    person = await new_person()
    assert (await person.tool("place_order", confirmation_id=await _preview(person)))["status"] == "PLACED"


async def test_two_previews_and_two_yeses_at_once_make_one_order(new_person):
    person = await new_person()
    first = await _preview(person)
    second = (await person.tool("preview_order"))["confirmation_id"]
    answers = await asyncio.gather(*(person.tool("place_order", confirmation_id=c) for c in (first, second, first, second)))
    assert sum(not a["refused"] for a in answers) == 1 and len(await person.orders()) == 1


async def test_the_users_own_limit_is_enforced(new_person):
    person = await new_person()
    await person.tool("add_to_cart", dish_id="D0001")
    refused = await person.tool("preview_order", max_total=300)
    assert refused["error"]["code"] == "OVER_LIMIT" and "confirmation_id" not in refused
    assert (await person.tool("preview_order", max_total=343))["confirmation_id"]


# ---------------------------------------------------------------- lifecycle


async def test_the_simulator_moves_an_order_through_every_step(new_person, db):
    person = await new_person()
    placed = await person.tool("place_order", confirmation_id=await _preview(person))
    order = await db.scalar(select(Order).where(Order.id == placed["order_id"]))
    assert orders.advance(order, order.placed_at) == []
    seen = ["PLACED"]
    for minute in range(0, order.eta_minutes + 1):
        seen += orders.advance(order, order.placed_at + timedelta(minutes=minute / orders.settings.sim_speed))
    assert tuple(seen) == orders.LIFECYCLE
    assert [e.status for e in order.events] == list(orders.LIFECYCLE)


async def test_a_server_that_slept_catches_up_without_skipping(new_person, db):
    person = await new_person()
    placed = await person.tool("place_order", confirmation_id=await _preview(person))
    order = await db.scalar(select(Order).where(Order.id == placed["order_id"]))
    assert orders.advance(order, order.placed_at + timedelta(days=1)) == ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


async def test_an_order_on_its_way_cannot_be_cancelled(new_person, db):
    person = await new_person()
    placed = await person.tool("place_order", confirmation_id=await _preview(person))
    long_ago = {s: (now() - timedelta(minutes=1)).isoformat() for s in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY")}
    schedule = long_ago | {"DELIVERED": (now() + timedelta(minutes=5)).isoformat()}
    await db.execute(update(Order).where(Order.id == placed["order_id"]).values(schedule=schedule))
    await db.commit()
    assert (await person.tool("cancel_order", order_id=placed["order_id"]))["error"]["code"] == "CANNOT_CANCEL"
    assert (await person.tool("track_order"))["status"] == "OUT_FOR_DELIVERY"


# ---------------------------------------------------------------- accounts


async def test_sign_up_log_in_and_log_out():
    email = f"Asha.{new_id()[:8]}@Example.com"  # new every time, so the tests can run again on the same database
    async with browser() as http:
        form = {"email": email, "password": "a long password", "name": "Asha", "diet": "jain", "allergens": ["nuts"], "city": "bombay", "budget": 400}
        made = await http.post("/api/auth/signup", json=form)
        assert made.status_code == 201 and made.json()["city"] == "Mumbai" and made.json()["allergens"] == ["peanut", "tree_nut"]
        cookie = made.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie
        assert (await http.get("/api/me")).json()["email"] == email.lower()
        await http.post("/api/auth/logout")
        assert (await http.get("/api/me")).status_code == 401
        assert (await http.post("/api/auth/signup", json=form)).json()["error"]["code"] == "EMAIL_TAKEN"
        assert (await http.post("/api/auth/login", json={"email": form["email"], "password": "wrong"})).status_code == 401
        assert (await http.post("/api/auth/login", json={"email": form["email"], "password": form["password"]})).status_code == 200


async def test_password_guessing_is_slowed_down():
    async with browser() as http:
        codes = [(await http.post("/api/auth/login", json={"email": "victim@example.com", "password": str(i)})).status_code for i in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429


async def test_another_website_cannot_use_our_cookie():
    async with browser() as http:
        await http.post("/api/auth/demo", json={"who": "veg"})
        attack = await http.post("/api/cart/items", json={"dish_id": "D0001"}, headers={"Origin": "https://evil.example"})
        assert attack.status_code == 403
        assert (await http.post("/api/cart/items", json={"dish_id": "D0001"}, headers={"Origin": "http://localhost:8000"})).status_code == 200


async def test_people_cannot_see_each_other(new_person):
    asha, kabir = await new_person(), await new_person()
    order = await asha.tool("place_order", confirmation_id=await _preview(asha))
    await asha.tool("add_to_cart", dish_id="D0001")
    assert await kabir.cart() == {} and await kabir.orders() == []
    assert (await kabir.http.get(f"/api/orders/{order['order_id']}")).status_code == 404
    assert (await kabir.http.post(f"/api/orders/{order['order_id']}/cancel")).status_code == 404
    await asha.say("hello")
    assert (await kabir.http.post("/api/chat", json={"message": "hi", "chat_id": asha.chat_id})).status_code == 404


async def test_a_disconnected_assistant_loses_access(new_person):
    person = await new_person()
    token = (await person.http.post("/api/tokens", json={"label": "Cursor"})).json()["token"]
    async with browser(headers={"Authorization": f"Bearer {token}"}) as assistant:
        assert (await assistant.get("/api/cart")).status_code == 200
        token_id = (await person.http.get("/api/tokens")).json()[0]["id"]
        await person.http.delete(f"/api/tokens/{token_id}")
        assert (await assistant.get("/api/cart")).status_code == 401


@pytest.mark.parametrize("path", ["/api/me", "/api/cart", "/api/orders", "/api/restaurants", "/api/tokens", "/api/chat/latest", "/api/orders/live"])
async def test_private_pages_need_a_sign_in(path):
    async with browser() as http:
        assert (await http.get(path)).status_code == 401


async def test_eval_token_accepts_what_test_scripts_send():
    async with browser() as http:
        for body in ({"diet": "non-veg", "allergens": "peanut, soy", "city": "bangalore"}, {"diet": "eggetarian", "budget": None}, {}):
            assert (await http.post("/api/eval/token", json=body)).status_code == 200, body
        assert (await http.post("/api/eval/token", json={"city": "Atlantis"})).status_code == 422


# ---------------------------------------------------------------- group orders


async def test_friends_order_together_each_with_their_own_rules(new_person):
    host = await new_person({"diet": "veg", "allergens": [], "city": "Chennai"})
    code = (await host.http.post("/api/groups", json={"restaurant_id": "R018"})).json()["code"]
    menu = [d for d in DISHES.values() if d["restaurant_id"] == "R018"]
    chicken = next(d for d in menu if d["veg_type"] == "nonveg")
    nutty = next(d for d in menu if "peanut" in d["allergens"])
    async with browser() as phone:
        joined = (await phone.post(f"/api/groups/{code}/join", json={"name": "Meera", "diet": "nonveg", "allergens": ["peanut"]})).json()
        key = {"X-Friend-Key": joined["key"]}
        assert (await phone.put(f"/api/groups/{code}/items/{nutty['id']}", json={"quantity": 1}, headers=key)).status_code == 409
        assert (await phone.put(f"/api/groups/{code}/items/{chicken['id']}", json={"quantity": 1}, headers=key)).status_code == 200
        assert (await phone.put(f"/api/groups/{code}/items/{chicken['id']}", json={"quantity": 2})).status_code == 403

        # The vegetarian host can still pay for it, because Meera is the one who will eat it.
        preview = await host.tool("preview_order")
        assert preview["items"][0]["for_name"] == "Meera"
        await phone.put(f"/api/groups/{code}/items/{chicken['id']}", json={"quantity": 2}, headers=key)
        assert (await host.tool("place_order", confirmation_id=preview["confirmation_id"]))["error"]["code"] == "CART_CHANGED"
        await host.http.post("/api/groups/mine/close")
        assert (await phone.put(f"/api/groups/{code}/items/{chicken['id']}", json={"quantity": 5}, headers=key)).status_code == 409
    fresh = await host.tool("preview_order")
    assert (await host.tool("place_order", confirmation_id=fresh["confirmation_id"]))["items"][0]["quantity"] == 2


# ---------------------------------------------------------------- deployment details


def test_neon_urls_are_translated():
    url, options = prepare_database_url("postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/db?sslmode=require&channel_binding=require")
    assert url == "postgresql+asyncpg://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/db?prepared_statement_cache_size=0"
    assert options["ssl"] == "require" and options["statement_cache_size"] == 0
    name = options["prepared_statement_name_func"]
    assert name() != name()  # two servers can share the pooler during a deploy
    assert prepare_database_url("sqlite:///x.db") == ("sqlite+aiosqlite:///x.db", {})
