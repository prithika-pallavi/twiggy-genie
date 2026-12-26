"""Tells open browser tabs that something changed.

Each tab waits on an event. Anything that changes a cart or an order, from the website, Genie or any MCP client,
calls wake(). So food added from Claude appears on the website's bill at once.
"""

import asyncio

_waiting: dict[str, set[asyncio.Event]] = {}


def wake(user_id: str) -> None:
    for event in _waiting.get(user_id, ()):
        event.set()


class Watcher:
    """Use as: async with Watcher(user_id) as watcher: await watcher.changed(timeout=20)"""

    def __init__(self, user_id: str):
        self.user_id, self.event = user_id, asyncio.Event()

    async def __aenter__(self) -> "Watcher":
        _waiting.setdefault(self.user_id, set()).add(self.event)
        return self

    async def __aexit__(self, *_) -> None:
        _waiting.get(self.user_id, set()).discard(self.event)
        if not _waiting.get(self.user_id):
            _waiting.pop(self.user_id, None)

    async def changed(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self.event.wait(), timeout)
            self.event.clear()
            return True
        except TimeoutError:
            return False
