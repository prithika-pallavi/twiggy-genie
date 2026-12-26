"""Puts everything together: the REST API, the MCP server at /mcp, Genie's chat and the built website."""

import asyncio
import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from mcp.server.auth.routes import create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

from app.api import account, chat, shop
from app.commerce import orders
from app.commerce.errors import ShopError
from app.config import PROJECT_DIR, settings
from app.db import engine, init_db
from app.headers import BrowserHeaders
from app.mcp_server import mcp, mcp_web
from app.oauth import TwiggyOAuth

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("mcp").setLevel(logging.WARNING)


class McpEndpoint:
    """Passes a request to the MCP app, which has its own bearer token check. A trailing slash is fine too."""

    async def __call__(self, scope, receive, send):
        path = scope["path"].rstrip("/")
        if path.endswith("oauth-protected-resource"):
            path += "/mcp"
        await mcp_web({**scope, "path": path, "raw_path": path.encode()}, receive, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    await orders.resume_active_orders()
    closing = asyncio.Event()
    simulator = asyncio.create_task(orders.run_simulator(closing))
    async with mcp.session_manager.run():
        yield
    # Let the simulator finish what it is doing. Cancelling it in the middle of a database call can hang the shutdown.
    closing.set()
    await simulator
    await engine.dispose()


app = FastAPI(
    title="Twiggy Commerce API",
    description="Restaurants, menus, carts and orders for Twiggy. The MCP server is at /mcp.",
    version="1.0.0",
    lifespan=lifespan,
)

# Any website may call the API with a bearer token. Cookies are never accepted from other sites.
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], expose_headers=["Mcp-Session-Id"]
)
app.add_middleware(BrowserHeaders)
app.add_middleware(GZipMiddleware, minimum_size=2000, compresslevel=5)  # live streams are left alone


@app.exception_handler(ShopError)
async def shop_error(_: Request, error: ShopError) -> JSONResponse:
    body = {"ok": False, "error": {"code": error.code, "message": error.message}, "next_step": error.next_step, **error.details}
    return JSONResponse(body, status_code=error.status)


@app.exception_handler(RequestValidationError)
async def bad_request(_: Request, error: RequestValidationError) -> JSONResponse:
    first = error.errors()[0]
    where = ".".join(str(p) for p in first["loc"] if p not in ("body", "query"))
    message = f"{where}: {first['msg']}" if where else first["msg"]
    return JSONResponse({"ok": False, "error": {"code": "BAD_REQUEST", "message": message}}, status_code=422)


@app.get("/healthz", tags=["health"])
async def healthz() -> dict:
    """For uptime monitors. It does not touch the database, so a free database can still go to sleep."""
    return {"ok": True}


app.include_router(account.router)
app.include_router(shop.router)
app.include_router(chat.router)

# Sign in for MCP clients. The protocol only allows this over HTTPS or on this machine.
if settings.is_https or "localhost" in settings.base_url or "127.0.0.1" in settings.base_url:
    app.router.routes.extend(
        create_auth_routes(
            TwiggyOAuth(),
            issuer_url=mcp.settings.auth.issuer_url,
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=["order"], default_scopes=["order"]
            ),
            revocation_options=RevocationOptions(enabled=True),
        )
    )

# /mcp and its discovery document.
for path in ("/mcp", "/mcp/", "/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
    app.router.routes.append(Route(path, endpoint=McpEndpoint()))

# Some Windows computers report .js files as plain text, and browsers then refuse to run them.
for kind, ending in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"), ("font/woff2", ".woff2")):
    mimetypes.add_type(kind, ending)

# The built website, if there is one. In development the site runs on its own server instead.
SITE = PROJECT_DIR / "frontend" / "dist"
if (SITE / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=SITE / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def website(path: str) -> FileResponse:
        """Serve files that exist, and the app itself for every other page address."""
        if path.startswith(("api/", "mcp", ".well-known/")):
            raise ShopError("NOT_FOUND", f"There is nothing at /{path}.", 404)
        file = (SITE / path).resolve()
        if path and file.is_file() and Path(SITE).resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(SITE / "index.html", headers={"Cache-Control": "no-cache"})
