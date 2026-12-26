"""Headers that make browsers stricter, and caching for files that never change."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings

_ALWAYS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",  # nobody can put our buttons inside their page
    "Referrer-Policy": "same-origin",  # a group link is private, so do not tell other sites about it
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
}
# Scripts, fonts and data may only come from our own server. The API reference at /docs loads its page from a CDN.
_POLICY = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
    "script-src 'self'; style-src 'self'; connect-src 'self'"
)


class BrowserHeaders:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _ALWAYS.items():
                    headers.setdefault(name, value)
                if settings.is_https:
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000")
                if headers.get("content-type", "").startswith("text/html") and not scope["path"].startswith(("/docs", "/redoc")):
                    headers["Content-Security-Policy"] = _POLICY
                if scope["path"].startswith("/assets/") and message["status"] == 200:
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"  # their names change when they do
            await send(message)

        await self.app(scope, receive, send_with_headers)
