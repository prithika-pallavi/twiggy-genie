"""The MCP server, seen through the official MCP client, in both generations of the protocol."""

from contextlib import asynccontextmanager

import httpx2
import pytest
from conftest import VEG, browser
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.main import app

REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}


both_protocols = pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])


@asynccontextmanager
async def connect(new_person, mode: str):
    person = await new_person()
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={"Authorization": f"Bearer {person.token}"}, timeout=30)
    async with http, Client(streamable_http_client("http://localhost:8000/mcp", http_client=http), mode=mode) as client:
        yield client


@both_protocols
async def test_every_tool_is_typed_and_described(new_person, mode):
    async with connect(new_person, mode) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) >= REQUIRED
    for tool in tools.values():
        assert tool.description and tool.annotations and tool.output_schema["properties"]["ok"]["type"] == "boolean"
        for name, field in tool.input_schema["properties"].items():
            assert field.get("description"), f"{tool.name}.{name} has no description"
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
    assert tools["place_order"].annotations.destructive_hint and tools["search_restaurants"].annotations.read_only_hint


@both_protocols
async def test_a_whole_order(new_person, mode):
    """call_tool also validates every answer against the published schema, so this checks the schemas too."""
    async with connect(new_person, mode) as client:

        async def call(tool: str, **arguments) -> dict:
            return (await client.call_tool(tool, arguments)).structured_content

        dish = (await call("search_restaurants", query="masala dosa", max_price=400))["results"][0]["matching_dishes"][0]
        assert (await call("get_menu", restaurant_id=dish["restaurant_id"]))["dishes"]
        await call("add_to_cart", dish_id=dish["dish_id"], quantity=2)
        assert (await call("view_cart"))["item_count"] == 2
        preview = await call("preview_order")
        assert preview["total"] == 2 * dish["price"] and preview["next_step"].startswith("Show this to the user")
        order = await call("place_order", confirmation_id=preview["confirmation_id"])
        assert (await call("track_order"))["order_id"] == order["order_id"]
        assert (await call("get_usuals"))["usuals"][0]["dish_id"] == dish["dish_id"]
        assert (await call("cancel_order"))["status"] == "CANCELLED"
        assert (await call("get_suggestions"))["dishes"]


@both_protocols
async def test_refusals_are_errors_the_model_can_read(new_person, mode):
    async with connect(new_person, mode) as client:
        result = await client.call_tool("add_to_cart", {"dish_id": "D0002"})
    assert result.is_error and "not vegetarian" in result.content[0].text
    assert result.structured_content["error"]["code"] == "DIET_BLOCKED"


async def test_common_spellings_of_arguments_work(new_person):
    person = await new_person()
    assert (await person.tool("add_to_cart", item_id="d0001", qty="2"))["total"] == 686
    assert (await person.tool("get_menu", id="Chaat Hub 1"))["restaurant"]["restaurant_id"] == "R001"
    preview = await person.tool("preview_order")
    assert (await person.tool("place_order", confirmationId=preview["confirmation_id"]))["status"] == "PLACED"


async def test_null_and_unknown_arguments_do_no_harm(new_person):
    """Smaller models send null for what they leave out, and sometimes invent an argument."""
    person = await new_person()
    empty = dict.fromkeys(("cuisine", "veg_only", "max_price", "min_rating", "max_eta_minutes", "min_spice", "max_spice", "avoid_allergens", "sort_by", "limit"))
    assert (await person.tool("search_restaurants", query="dosa", **empty))["results"]
    assert (await person.tool("search_restaurants", query=None))["results"]
    assert (await person.tool("get_menu", restaurant_id="R001", only_safe=None))["ok"]
    assert (await person.tool("add_to_cart", dish_id="D0001", quantity=None, replace_cart=None, note="less oil"))["item_count"] == 1
    preview = await person.tool("preview_order", max_total=None, address="221B Baker Street")
    assert preview["ok"] and "Baker" not in preview["delivery_address"]


async def test_wrong_input_gets_a_helpful_error(new_person):
    person = await new_person()
    assert (await person.tool("get_menu", restaurant_id="R999"))["error"]["code"] == "RESTAURANT_NOT_FOUND"
    assert (await person.tool("add_to_cart", dish_id="'; DROP TABLE dishes; --"))["error"]["code"] == "DISH_NOT_FOUND"
    assert (await person.tool("search_restaurants", cuisine="Klingon"))["error"]["code"] == "UNKNOWN_CUISINE"
    assert (await person.tool("place_order"))["refused"]


async def test_no_token_no_entry():
    async with browser() as http:
        for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
            reply = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers)
            assert reply.status_code == 401 and "resource_metadata" in reply.headers["www-authenticate"]


async def test_assistants_can_discover_how_to_sign_in():
    async with browser() as http:
        resource = (await http.get("/.well-known/oauth-protected-resource/mcp")).json()
        server = (await http.get("/.well-known/oauth-authorization-server")).json()
    assert resource["resource"] == "http://localhost:8000/mcp" and resource["authorization_servers"] == [server["issuer"]]
    assert server["code_challenge_methods_supported"] == ["S256"] and server["registration_endpoint"]


async def test_a_change_made_by_an_assistant_reaches_the_website(new_person):
    """The website shows the same cart, because there is only one."""
    person = await new_person(VEG)
    await person.tool("add_to_cart", dish_id="D0001")
    assert await person.cart() == {"Mysore Masala Dosa": 1}
