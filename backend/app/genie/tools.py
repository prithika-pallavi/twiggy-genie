"""Genie's hands.

Genie has no private way into the shop. Every action goes through /mcp with the user's own bearer token, exactly
like Claude or Cursor would do it: same authentication, same schemas, same refusals. The only shortcut is that the
HTTP request is handed to the app inside this process instead of travelling over the network.
"""

import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.commerce.language import read_request
from app.commerce.safety import label
from app.config import settings
from app.mcp_server import mcp_web

Emit = Callable[[dict], Awaitable[None]]


class Toolbox:
    def __init__(self, token: str, emit: Emit, known_dishes: list[dict]):
        self.token, self.emit = token, emit
        self.trace: list[dict] = []  # what was called, with what, and what came back
        self.names = {d["dish_id"]: d["name"] for d in known_dishes if d}  # so steps show names, not ids

    async def __aenter__(self) -> "Toolbox":
        self._http = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=mcp_web),
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=30,
        )
        self._client = Client(
            streamable_http_client(f"{settings.base_url}/mcp", http_client=self._http),
            mode="2026-07-28",
            # The server builds every answer from its published schema, and the tests check that with a strict client.
            # Checking it again here took three quarters of the processor time of a chat message.
            validate_tool_results=False,
        )
        await self._http.__aenter__()
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *error) -> None:
        await self._client.__aexit__(*error)
        await self._http.__aexit__(*error)

    async def call(self, tool: str, **arguments: Any) -> dict:
        """Call a tool, show it to the user while it runs, and return its structured answer."""
        # Leave out what was not set. Compare carefully: in Python 0 == False, and quantity 0 means "remove".
        arguments = {k: v for k, v in arguments.items() if v is not None and v is not False and v != "" and v != []}
        step = {"id": len(self.trace) + 1, "tool": tool, "label": describe_call(tool, arguments, self.names), "arguments": arguments}
        await self.emit({"type": "tool", **step, "status": "running"})
        started = time.perf_counter()
        result = await self._client.call_tool(tool, arguments)
        answer = result.structured_content or {"ok": False, "error": {"code": "TOOL_FAILED", "message": _text(result)}}
        step |= {
            "status": "refused" if result.is_error else "done",
            "summary": answer.get("message") or answer.get("error", {}).get("message", ""),
            "ms": round((time.perf_counter() - started) * 1000),
        }
        self.trace.append(step)
        await self.emit({"type": "tool", **step})
        places = [d for r in answer.get("results", []) for d in r["matching_dishes"]]
        for place in [*answer.get("results", []), answer]:  # so steps can say "Urban Junction 109" and not "R109"
            if place.get("restaurant_id"):
                self.names[place["restaurant_id"]] = place.get("name") or place.get("restaurant_name") or ""
        for dish in places + [d for key in ("alternatives", "dishes", "items", "usuals") for d in answer.get(key, [])]:
            self.names[dish["dish_id"]] = dish["name"]
        return answer


def _text(result) -> str:
    return " ".join(getattr(block, "text", "") for block in result.content)


def describe_call(tool: str, a: dict, names: dict[str, str]) -> str:
    """A tool call in words a customer understands."""
    dish = names.get(a.get("dish_id", ""), a.get("dish_id"))
    if tool == "search_restaurants":
        what, place = a.get("query") or a.get("cuisine") or "food", ""
        named = read_request(what).restaurant
        if named and named in what.lower():
            start = what.lower().index(named)
            place, what = what[start : start + len(named)].title(), " ".join((what[:start] + what[start + len(named) :]).split())
        what = {"meal": "a meal", "snack": "a snack", "dessert": "a dessert", "light": "something light"}.get(what, what)
        limits = [
            f"up to ₹{a['max_price']}" if "max_price" in a else "",
            f"within {a['max_eta_minutes']} minutes" if "max_eta_minutes" in a else "",
            "spicy" if a.get("min_spice") else "mild" if "max_spice" in a else "",
            f"without {', '.join(map(label, a['avoid_allergens']))}" if a.get("avoid_allergens") else "",
        ]
        looking = f"Search {place} for {what or 'food'}" if place else f"Search for {what}"
        return ", ".join([looking, *filter(None, limits)])
    return {
        "get_menu": f"Open the menu of {names.get(a.get('restaurant_id', ''), a.get('restaurant_id'))}",
        "add_to_cart": f"Add {a.get('quantity', 1)} x {dish} to the cart",
        "update_cart_item": f"Set {dish} to {a['quantity']}" if a.get("quantity") else f"Remove {dish}",
        "view_cart": "Check the cart",
        "preview_order": "Prepare the order preview",
        "place_order": "Place the order",
        "track_order": "Check the order status",
        "cancel_order": "Cancel the order",
        "get_usuals": "Look at past orders",
        "get_suggestions": "Look at the time and weather",
    }.get(tool, tool)
