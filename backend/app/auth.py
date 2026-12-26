"""Passwords, access tokens and "who is calling?".

One kind of token works everywhere: the website keeps it in a cookie, MCP clients send it as a bearer token.
We store only a hash, so a leaked database does not leak anyone's access.
"""

import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.commerce.errors import ShopError
from app.commerce.geo import clean_city, locate
from app.commerce.safety import clean_allergens, clean_diet
from app.db import get_db
from app.models import AccessToken, Profile, User, now
from app.schemas import ProfileIn, ProfileOut

COOKIE = "twiggy_session"
LIFETIME_DAYS = {"web": 14, "mcp": 90, "eval": 30, "oauth": 30}

_hasher = PasswordHasher()  # Argon2id with the library's recommended settings
_DUMMY_HASH = _hasher.hash("not a real password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Takes the same time whether or not the account exists, so nobody can probe for emails."""
    try:
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def hash_token(raw: str) -> str:
    # Tokens are long and random, so a fast hash is enough. Passwords are not, so they get Argon2.
    return hashlib.sha256(raw.encode()).hexdigest()


async def issue_token(db: AsyncSession, user_id: str, kind: str, label: str = "") -> str:
    """Creates a token and returns it. This is the only time the real value exists."""
    raw = "twg_" + secrets.token_urlsafe(32)
    expires = now() + timedelta(days=LIFETIME_DAYS[kind])
    db.add(AccessToken(user_id=user_id, token_hash=hash_token(raw), kind=kind, label=label[:60], expires_at=expires))
    await db.commit()
    return raw


async def token_row(db: AsyncSession, raw: str | None) -> AccessToken | None:
    if not raw:
        return None
    row = await db.scalar(select(AccessToken).where(AccessToken.token_hash == hash_token(raw)))
    return row if row and row.revoked_at is None and row.expires_at > now() else None


def _raw_token(request: Request) -> tuple[str | None, bool]:
    """Returns the token and whether it came from the cookie."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip(), False
    return request.cookies.get(COOKIE), True


async def signed_in(request: Request, db: Annotated[AsyncSession, Depends(get_db)]) -> User:
    """FastAPI dependency. Every private endpoint uses it, and gets the caller's own user and nobody else's."""
    raw, from_cookie = _raw_token(request)
    if from_cookie and raw and request.method not in ("GET", "HEAD"):
        # Browsers attach cookies by themselves, so make sure the request started on our own site.
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host") and not _is_dev_server(origin):
            raise ShopError("WRONG_ORIGIN", "This request came from another website.", 403)
    row = await token_row(db, raw)
    if row is None:
        raise ShopError("NOT_SIGNED_IN", "Sign in first.", 401)
    request.state.raw_token = raw
    return await db.get(User, row.user_id)


def _is_dev_server(origin: str) -> bool:
    return urlsplit(origin).netloc in ("localhost:5173", "127.0.0.1:5173")


CurrentUser = Annotated[User, Depends(signed_in)]
Db = Annotated[AsyncSession, Depends(get_db)]


class RateLimit:
    """A small in-memory limiter. Enough to stop password guessing on one server."""

    def __init__(self, calls: int, seconds: int):
        self.calls, self.seconds = calls, seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        moment, hits = time.monotonic(), self.hits[key]
        while hits and moment - hits[0] > self.seconds:
            hits.popleft()
        if len(hits) >= self.calls:
            raise ShopError("TOO_MANY_REQUESTS", "Too many attempts. Wait a few minutes and try again.", 429)
        hits.append(moment)
        if len(self.hits) > 5000:  # forget idle callers
            for stale in [k for k, v in self.hits.items() if not v or moment - v[-1] > self.seconds]:
                del self.hits[stale]


# ---------------------------------------------------------------- profiles


def apply_profile(profile: Profile, data: ProfileIn) -> None:
    """Validate and copy the fields that were sent. Fields that were left out stay as they are."""
    if data.diet is not None:
        diet = clean_diet(data.diet)
        if diet is None:
            raise ShopError("BAD_DIET", "diet must be veg, jain, eggetarian or nonveg.", 422)
        profile.diet = diet
    if data.allergens is not None:
        profile.allergens = clean_allergens(data.allergens)
    if data.budget is not None:
        profile.budget = data.budget or None  # zero means no budget
    if data.city is not None:
        city = clean_city(data.city)
        if city is None:
            raise ShopError(
                "BAD_CITY", "Twiggy delivers in Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune.", 422
            )
        if city != profile.city:
            profile.city, profile.address = city, "City centre"
        profile.lat, profile.lng = locate(city, profile.address)
    if data.address is not None:
        profile.address = " ".join(data.address.split()) or "City centre"
        profile.lat, profile.lng = locate(profile.city, profile.address)


async def create_user(
    db: AsyncSession, data: ProfileIn, kind: str = "member", email: str | None = None, password: str | None = None
) -> User:
    lat, lng = locate("Bengaluru")
    user = User(kind=kind, email=email, name=(data.name or "").strip(), password_hash=hash_password(password) if password else None)
    user.profile = Profile(diet="nonveg", allergens=[], city="Bengaluru", address="City centre", lat=lat, lng=lng)
    apply_profile(user.profile, data)
    db.add(user)
    await db.commit()
    return user


def describe_user(user: User) -> ProfileOut:
    p = user.profile
    return ProfileOut(
        name=user.name, email=user.email, kind=user.kind, diet=p.diet, allergens=list(p.allergens or []),
        budget=p.budget, city=p.city, address=p.address,
    )  # fmt: skip
