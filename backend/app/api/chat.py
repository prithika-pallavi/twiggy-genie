"""Genie's chat endpoint. Streams tool calls and words to the browser as they happen."""

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.shop import SSE_HEADERS, sse
from app.auth import CurrentUser, Db, RateLimit
from app.commerce.errors import ShopError
from app.db import SessionLocal
from app.genie.agent import MAX_MESSAGE, Genie
from app.models import Chat, ChatMessage, User

router = APIRouter(prefix="/api/chat", tags=["genie"])
log = logging.getLogger("twiggy.genie")
chat_limit = RateLimit(calls=60, seconds=60)


class MessageIn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    chat_id: str | None = None


async def _get_chat(db, user: User, chat_id: str | None) -> Chat:
    if chat_id:
        chat = await db.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user.id))
        if chat is None:
            raise ShopError("CHAT_NOT_FOUND", "That chat does not exist.", 404)
        return chat
    chat = Chat(user_id=user.id, state={})
    db.add(chat)
    await db.commit()
    return chat


@router.post("")
async def send_message(data: MessageIn, request: Request, user: CurrentUser, db: Db) -> StreamingResponse:
    chat_limit.check(user.id)
    chat_id = (await _get_chat(db, user, data.chat_id)).id
    user_id, token = user.id, request.state.raw_token
    await db.commit()  # give the database connection back now, or every open chat would keep one while it streams
    events: asyncio.Queue[dict | None] = asyncio.Queue()

    async def work() -> None:
        try:
            async with SessionLocal() as session:
                person, chat = await session.get(User, user_id), await session.get(Chat, chat_id)
                await Genie(session, person, chat, token, events.put).answer(data.message)
        except Exception:
            log.exception("Genie failed to answer")
            await events.put({"type": "error", "message": "Something went wrong on our side. Nothing was ordered. Please try again."})
        finally:
            await events.put(None)

    async def stream():
        yield sse("start", {"chat_id": chat_id})
        task = asyncio.create_task(work())
        while (event := await events.get()) is not None:
            yield sse(event.pop("type"), event)
        await task

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/latest")
async def latest_chat(user: CurrentUser, db: Db) -> dict:
    """The most recent chat, so a page reload does not lose the conversation."""
    chat = await db.scalar(select(Chat).where(Chat.user_id == user.id).order_by(Chat.created_at.desc()).limit(1))
    if chat is None:
        return {"chat_id": None, "messages": []}
    rows = await db.scalars(select(ChatMessage).where(ChatMessage.chat_id == chat.id).order_by(ChatMessage.at))
    return {"chat_id": chat.id, "messages": [{"id": m.id, "role": m.role, **m.content} for m in rows]}
