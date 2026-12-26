"""Database connection, table creation and seeding."""

import json
from collections.abc import AsyncIterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from sqlalchemy import event, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import BACKEND_DIR, settings
from app.models import Base, Dish, Restaurant


def prepare_database_url(url: str) -> tuple[str, dict]:
    """Turn the URL a host gives you into one the async driver accepts.

    Neon hands out postgresql://...?sslmode=require&channel_binding=require. The asyncpg driver does
    not understand those two options, so they are removed and SSL is switched on another way.
    """
    if url.startswith("sqlite"):
        if url.startswith("sqlite:///"):
            url = url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
        return url, {}

    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)

    connect_args: dict = {}
    if sslmode in ("require", "verify-ca", "verify-full"):
        connect_args["ssl"] = "require" if sslmode == "require" else sslmode
    if "-pooler." in (parts.hostname or ""):
        # Neon's pooler shares connections between clients. So prepared statements cannot be cached, and their
        # names must be unique, or the old and the new server could trip over each other during a deploy.
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_name_func"] = lambda: f"__asyncpg_{uuid4()}__"
        query["prepared_statement_cache_size"] = "0"

    clean = urlunsplit(("postgresql+asyncpg", parts.netloc, parts.path, urlencode(query), ""))
    return clean, connect_args


_url, _connect_args = prepare_database_url(settings.database_url)
IS_SQLITE = _url.startswith("sqlite")

engine = create_async_engine(
    _url,
    connect_args=_connect_args,
    **({} if IS_SQLITE else {"pool_size": 10, "max_overflow": 10, "pool_pre_ping": True, "pool_recycle": 240}),
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

if IS_SQLITE:

    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_settings(connection, _record):
        # WAL lets readers and one writer work at the same time. busy_timeout waits instead of failing.
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=8000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency. One session per request."""
    async with SessionLocal() as session:
        yield session


async def init_db() -> None:
    """Create the tables and load the dataset the first time the app starts."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with SessionLocal() as session:
        if await session.scalar(select(func.count()).select_from(Restaurant)):
            return
        restaurants = json.loads((BACKEND_DIR / "data" / "restaurants.json").read_text(encoding="utf-8"))
        dishes = json.loads((BACKEND_DIR / "data" / "dishes.json").read_text(encoding="utf-8"))
        await session.execute(insert(Restaurant), restaurants)
        for start in range(0, len(dishes), 500):
            await session.execute(insert(Dish), dishes[start : start + 500])
        await session.commit()
