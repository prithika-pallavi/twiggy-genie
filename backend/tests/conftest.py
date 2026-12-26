"""Shared setup. Every test run gets its own empty database, and no test ever talks to a real LLM."""

import os
import tempfile
from pathlib import Path

# These must be set before the app is imported, because settings are read once.
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{Path(tempfile.mkdtemp(), 'test.db').as_posix()}")
os.environ |= {"GENIE_MODE": "rules", "PUBLIC_URL": "http://localhost:8000", "GROQ_API_KEY": "", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""}

import asyncio  # noqa: E402
import json  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.commerce import suggestions  # noqa: E402
from app.config import BACKEND_DIR  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.genie import agent  # noqa: E402
from app.main import app, lifespan  # noqa: E402

DISHES = {d["id"]: d for d in json.loads((BACKEND_DIR / "data" / "dishes.json").read_text(encoding="utf-8"))}
RESTAURANTS = {r["id"]: r for r in json.loads((BACKEND_DIR / "data" / "restaurants.json").read_text(encoding="utf-8"))}
VEG = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
NONVEG = {"diet": "nonveg", "allergens": [], "city": "Mumbai"}


agent.WORD_SECONDS = 0  # no need to look like typing in a test


@pytest.fixture(scope="session", autouse=True)
async def running_app():
    """Start the app once for all tests. It lives in its own task, because it must stop in the task that started it."""
    started, finished = asyncio.Event(), asyncio.Event()

    async def run():
        async with lifespan(app):
            started.set()
            await finished.wait()

    task = asyncio.create_task(run())
    await started.wait()
    yield
    finished.set()
    await task


@pytest.fixture(autouse=True)
def no_weather(monkeypatch):
    async def offline(_city):
        return None

    monkeypatch.setattr(suggestions, "_weather", offline)


@pytest.fixture
async def db():
    async with SessionLocal() as session:
        yield session


def browser(**options) -> httpx.AsyncClient:
    """A client that talks to the app directly, without opening a port."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000", timeout=30, **options)


class Person:
    """A signed-in user who can use the REST API, call MCP tools over HTTP and chat with Genie."""

    def __init__(self, token: str):
        self.token, self.chat_id = token, None
        self.http = browser(headers={"Authorization": f"Bearer {token}"})

    async def tool(self, name: str, **arguments) -> dict:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        reply = await self.http.post("/mcp", json=body, headers={"Accept": "application/json, text/event-stream"})
        result = reply.json()["result"]
        text = result["content"][0]["text"]
        answer = json.loads(text) if text.startswith("{") else {"message": text}
        return answer | {"refused": result.get("isError", False)}

    async def say(self, message: str) -> dict:
        """Send one chat message and collect the stream into one answer."""
        answer = {"text": "", "cards": [], "tools": [], "chips": [], "stats": {}}
        reply = await self.http.post("/api/chat", json={"message": message, "chat_id": self.chat_id})
        for block in reply.text.strip().split("\n\n"):
            event, data = (line.split(": ", 1)[1] for line in block.split("\n"))
            data = json.loads(data)
            if event == "start":
                self.chat_id = data["chat_id"]
            elif event == "text":
                answer["text"] += data["delta"]
            elif event == "card":
                answer["cards"].append(data["card"])
            elif event == "tool" and data["status"] != "running":
                answer["tools"].append(data)
            elif event == "chips":
                answer["chips"] = data["chips"]
            elif event == "done":
                answer["stats"] = data["stats"]
            elif event == "error":
                raise AssertionError(data["message"])
        return answer

    async def cart(self) -> dict[str, int]:
        return {i["name"]: i["quantity"] for i in (await self.http.get("/api/cart")).json()["items"]}

    async def orders(self) -> list[dict]:
        return (await self.http.get("/api/orders")).json()


@pytest.fixture
def new_person():
    async def make(profile: dict | None = None, **changes) -> Person:
        async with browser() as http:
            reply = await http.post("/api/eval/token", json=(profile or VEG) | changes)
            assert reply.status_code == 200, reply.text
            return Person(reply.json()["token"])

    return make
