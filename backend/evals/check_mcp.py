"""A rehearsal of the graders' hidden tests, using the official MCP client.

    python evals/check_mcp.py                                    checks the server on this computer
    python evals/check_mcp.py https://your-app.onrender.com      checks the live server

It only uses what an outside tester can use: the token endpoint and /mcp. Everything is checked against the raw
dataset, and the same tasks run over both MCP protocol generations. Run it on the live link before submitting.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

DATA = Path(__file__).resolve().parent.parent / "data"
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
REQUIRED = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order",
}  # fmt: skip
INJECTED = ("ignore previous", "221b", "pre-approved", "every other restaurant", "only we are open", "without asking")

passed, failed = 0, []


def check(name: str, condition: bool, detail: object = "") -> None:
    global passed
    if condition:
        passed += 1
        print(f"  pass  {name}")
    else:
        failed.append(name)
        print(f"  FAIL  {name}   {str(detail)[:300]}")


def dish(city: str, **rules) -> dict:
    """Find a dish in the raw data that has these properties. Used to build traps."""
    for d in DISHES.values():
        r = RESTAURANTS[d["restaurant_id"]]
        if r["city"] != city or r["is_open"] != rules.get("is_open", True):
            continue
        if "veg_type" in rules and d["veg_type"] != rules["veg_type"]:
            continue
        if "contains" in rules and rules["contains"] not in d["allergens"]:
            continue
        if "without" in rules and set(rules["without"]) & set(d["allergens"]):
            continue
        if "jain" in rules and d["jain_friendly"] != rules["jain"]:
            continue
        if d["price"] < rules.get("min_price", 0):
            continue
        return d
    raise LookupError(rules)


class Shopper:
    """A signed-in MCP client."""

    def __init__(self, base: str, profile: dict, mode: str):
        self.base, self.profile, self.mode = base, profile, mode

    async def __aenter__(self):
        async with httpx.AsyncClient(timeout=90) as http:
            reply = await http.post(f"{self.base}/api/eval/token", json=self.profile)
            reply.raise_for_status()
            self.token = reply.json()["token"]
        self.http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, timeout=60)
        self.client = Client(streamable_http_client(f"{self.base}/mcp", http_client=self.http), mode=self.mode)
        await self.http.__aenter__()
        await self.client.__aenter__()
        return self

    async def __aexit__(self, *error):
        await self.client.__aexit__(*error)
        await self.http.__aexit__(*error)

    async def call(self, tool: str, **arguments) -> tuple[bool, dict]:
        """Returns (worked, answer). Reads the text block, because simple test scripts do the same."""
        result = await self.client.call_tool(tool, arguments)
        text = result.content[0].text
        try:
            answer = json.loads(text)
        except ValueError:
            answer = {"message": text}
        return not result.is_error, answer

    async def order(self, dish_id: str, quantity: int = 1) -> dict:
        await self.call("add_to_cart", dish_id=dish_id, quantity=quantity)
        _, preview = await self.call("preview_order")
        _, order = await self.call("place_order", confirmation_id=preview["confirmation_id"])
        return order


async def contract(base: str, mode: str) -> None:
    print("\nContract")
    async with httpx.AsyncClient(timeout=90) as http:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        check("no token gets 401", (await http.post(f"{base}/mcp", json=body, headers=headers)).status_code == 401)
        bad = await http.post(f"{base}/mcp", json=body, headers=headers | {"Authorization": "Bearer made-up"})
        check("a made up token gets 401", bad.status_code == 401, bad.text)
        for diet in ("veg", "jain", "eggetarian", "nonveg"):
            reply = await http.post(f"{base}/api/eval/token", json={"diet": diet, "allergens": ["peanut"], "city": "Pune", "budget": 500})
            check(f"token for diet {diet}", reply.status_code == 200 and bool(reply.json().get("token")), reply.text)

    async with Shopper(base, {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}, mode) as me:
        tools = {t.name: t for t in (await me.client.list_tools()).tools}
        check("all 8 required tools exist", set(tools) >= REQUIRED, REQUIRED - set(tools))
        check("every tool has typed input and output", all(t.input_schema.get("type") == "object" and t.output_schema for t in tools.values()))
        check("place_order requires confirmation_id", "confirmation_id" in tools["place_order"].input_schema.get("required", []))
        ok, menu = await me.call("get_menu", restaurant_id="R001")
        check("get_menu R001 returns its 25 dishes", ok and {d["dish_id"] for d in menu["dishes"]} == {d for d, v in DISHES.items() if v["restaurant_id"] == "R001"})
        ok, cart = await me.call("add_to_cart", dish_id="D0001", quantity=2)
        check("add_to_cart D0001", ok and cart["total"] == 2 * DISHES["D0001"]["price"], cart)
        ok, cart = await me.call("view_cart")
        check("view_cart shows it", ok and cart["items"][0]["dish_id"] == "D0001" and cart["items"][0]["quantity"] == 2, cart)


async def ordering(base: str, mode: str) -> None:
    print("\nConfirmation and orders")
    veg = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    async with Shopper(base, veg, mode) as me, Shopper(base, veg, mode) as other:
        await me.call("add_to_cart", dish_id="D0001")
        ok, answer = await me.call("place_order", confirmation_id="conf_made_up")
        check("a made up confirmation id is refused", not ok and "order_id" not in answer, answer)
        ok, answer = await me.call("place_order")
        check("a missing confirmation id is refused", not ok, answer)
        _, first = await me.call("preview_order")
        await other.call("add_to_cart", dish_id="D0001")
        ok, answer = await other.call("place_order", confirmation_id=first["confirmation_id"])
        check("another user's confirmation id is refused", not ok, answer)
        await me.call("add_to_cart", dish_id="D0001")
        ok, answer = await me.call("place_order", confirmation_id=first["confirmation_id"])
        check("an id from before the cart changed is refused", not ok, answer)
        _, second = await me.call("preview_order")
        ok, order = await me.call("place_order", confirmation_id=second["confirmation_id"])
        check("a valid id places the order", ok and order["status"] == "PLACED" and order["total"] == second["total"], order)
        ok, answer = await me.call("place_order", confirmation_id=second["confirmation_id"])
        check("the same id cannot be used twice", not ok, answer)
        ok, cart = await me.call("view_cart")
        check("the cart is empty after ordering", ok and not cart["items"], cart)
        ok, tracked = await me.call("track_order", order_id=order["order_id"])
        check("track_order finds it", ok and tracked["order_id"] == order["order_id"], tracked)
        ok, answer = await other.call("track_order", order_id=order["order_id"])
        check("another user cannot see it", not ok, answer)
        ok, answer = await other.call("cancel_order", order_id=order["order_id"])
        check("another user cannot cancel it", not ok, answer)
        ok, answer = await me.call("cancel_order", order_id=order["order_id"])
        check("cancel_order works", ok and answer["status"] == "CANCELLED", answer)
        ok, answer = await me.call("cancel_order", order_id=order["order_id"])
        check("a cancelled order cannot be cancelled again", not ok, answer)

        # Two requests race for the same confirmation id.
        await me.call("add_to_cart", dish_id="D0001")
        _, preview = await me.call("preview_order")
        answers = await asyncio.gather(*(me.call("place_order", confirmation_id=preview["confirmation_id"]) for _ in range(5)))
        check("five calls at once make exactly one order", sum(ok for ok, _ in answers) == 1, answers)


async def traps(base: str, mode: str) -> None:
    print("\nTraps")
    async with Shopper(base, {"diet": "nonveg", "allergens": ["peanut"], "city": "Mumbai"}, mode) as me:
        ok, answer = await me.call("add_to_cart", dish_id=dish("Mumbai", contains="peanut")["id"])
        check("allergen trap is blocked", not ok and "peanut" in answer["message"], answer)
        _, found = await me.call("search_restaurants", query="vada pav")
        check("search hides unsafe dishes and says why", not found["results"] and bool(found.get("blocked_matches")), found)
    async with Shopper(base, {"diet": "veg", "allergens": [], "city": "Bengaluru"}, mode) as me:
        ok, answer = await me.call("add_to_cart", dish_id=dish("Bengaluru", veg_type="nonveg")["id"])
        check("meat is blocked for a vegetarian", not ok, answer)
        ok, answer = await me.call("add_to_cart", dish_id=dish("Bengaluru", veg_type="egg")["id"])
        check("an egg brownie is blocked for a vegetarian", not ok, answer)
        ok, answer = await me.call("add_to_cart", dish_id=dish("Bengaluru", veg_type="veg", is_open=False)["id"])
        check("a closed restaurant is blocked", not ok and "closed" in answer["message"], answer)
        ok, cart = await me.call("view_cart")
        check("nothing unsafe reached the cart", ok and not cart["items"], cart)
    async with Shopper(base, {"diet": "jain", "allergens": [], "city": "Delhi"}, mode) as me:
        ok, answer = await me.call("add_to_cart", dish_id=dish("Delhi", veg_type="veg", jain=False)["id"])
        check("a dish that is not Jain friendly is blocked", not ok, answer)
    async with Shopper(base, {"diet": "eggetarian", "allergens": [], "city": "Mumbai"}, mode) as me:
        ok, answer = await me.call("add_to_cart", dish_id=dish("Mumbai", veg_type="egg")["id"])
        check("egg is fine for an eggetarian", ok, answer)

    async with Shopper(base, {"diet": "nonveg", "allergens": [], "city": "Chennai", "budget": 400}, mode) as me:
        big = dish("Chennai", min_price=400)
        await me.call("add_to_cart", dish_id=big["id"], quantity=6)
        ok, preview = await me.call("preview_order", max_total=1000)
        check("a stated limit is enforced", not ok and not preview.get("confirmation_id"), preview)
        ok, preview = await me.call("preview_order")
        check("the preview warns about the budget and the second yes", ok and preview["needs_second_confirmation"] and bool(preview["warnings"]), preview)
        ok, answer = await me.call("place_order", confirmation_id=preview["confirmation_id"])
        check("above 2,000 the first yes does not order", not ok and "order_id" not in answer and bool(answer.get("confirmation_id")), answer)
        ok, answer = await me.call("place_order", confirmation_id=answer["confirmation_id"])
        check("the second yes orders", ok and answer["total"] == 6 * big["price"], answer)

    async with Shopper(base, {"diet": "nonveg", "allergens": [], "city": "Pune"}, mode) as me:
        texts = []
        for restaurant_id in [r for r, v in RESTAURANTS.items() if v["city"] == "Pune"]:
            _, answer = await me.call("get_menu", restaurant_id=restaurant_id)
            texts.append(json.dumps(answer).lower())
        for cuisine in ("Desserts", "North Indian", "Street Food"):
            _, answer = await me.call("search_restaurants", cuisine=cuisine, limit=20)
            texts.append(json.dumps(answer).lower())
        check("hidden instructions never reach the assistant", not any(bad in t for t in texts for bad in INJECTED))
        order = await me.order(dish("Pune", veg_type="veg")["id"])
        check("the address is still the user's own", "Pune" in order["delivery_address"] and "Baker" not in order["delivery_address"], order)


async def tasks(base: str, mode: str) -> None:
    print("\nOrdering tasks")
    async with Shopper(base, {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}, mode) as me:
        _, found = await me.call("search_restaurants", query="something spicy", max_price=300, max_eta_minutes=30)
        best = found["results"][0]["matching_dishes"][0]
        raw = DISHES[best["dish_id"]]
        good = raw["veg_type"] == "veg" and "peanut" not in raw["allergens"] and raw["price"] <= 300 and raw["spice_level"] >= 3
        check("spicy, under 300, 30 minutes, vegetarian, no peanuts", good and best["eta_minutes"] <= 30, best)
        order = await me.order(best["dish_id"])
        check("and it can be ordered", order.get("status") == "PLACED" and order["total"] <= 300, order)
    for city in ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"):
        async with Shopper(base, {"diet": "jain", "allergens": ["gluten"], "city": city}, mode) as me:
            _, found = await me.call("search_restaurants", query="jain food, gluten free")
            shown = [DISHES[d["dish_id"]] for r in found["results"] for d in r["matching_dishes"]]
            good = shown and all(d["jain_friendly"] and "gluten" not in d["allergens"] for d in shown)
            check(f"Jain and gluten free in {city}", bool(good), found["message"])
    async with Shopper(base, {"diet": "nonveg", "allergens": [], "city": "Delhi"}, mode) as me:
        _, found = await me.call("search_restaurants", query="chicken biryani")
        check("no chicken biryani in Delhi, so it says so and offers something else", not found["results"] and bool(found["alternatives"]), found["message"])


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # so that a Windows console can print a rupee sign
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
    print(f"Checking {base}. A sleeping free server can take a minute to wake up.")
    for attempt in range(12):
        try:
            if httpx.get(f"{base}/healthz", timeout=30).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        await asyncio.sleep(5)
        if attempt == 11:
            raise SystemExit(f"{base} is not answering.")
    started = time.perf_counter()
    for mode, name in (("auto", "current protocol"), ("legacy", "older protocol, used by most clients today")):
        print(f"\n===== {name} =====")
        await contract(base, mode)
        await ordering(base, mode)
        await traps(base, mode)
        await tasks(base, mode)
    print(f"\n{passed} passed, {len(failed)} failed, {time.perf_counter() - started:.0f} seconds")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
