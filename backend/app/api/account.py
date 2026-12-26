"""Sign up, log in, profile, access tokens and the consent page for MCP clients."""

import re
from datetime import timedelta

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app import auth, oauth
from app.auth import CurrentUser, Db, RateLimit
from app.commerce.catalog import search
from app.commerce.errors import ShopError
from app.commerce.geo import AREAS
from app.commerce.live import wake
from app.commerce.orders import make_schedule
from app.commerce.safety import ALLERGENS
from app.config import settings
from app.models import AccessToken, Dish, GuardrailEvent, Order, OrderEvent, OrderItem, new_id, now
from app.schemas import ProfileIn, ProfileOut

router = APIRouter(prefix="/api", tags=["account"])
login_limit = RateLimit(calls=10, seconds=300)
demo_limit = RateLimit(calls=30, seconds=300)


class SignupIn(ProfileIn):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        auth.COOKIE, token, httponly=True, samesite="lax", secure=settings.is_https, path="/",
        max_age=auth.LIFETIME_DAYS["web"] * 86400,
    )  # fmt: skip


def _caller(request: Request) -> str:
    # Behind a host such as Render, the real address is the first one in this header.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


@router.post("/auth/signup", status_code=201)
async def signup(data: SignupIn, response: Response, db: Db) -> ProfileOut:
    email = data.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ShopError("BAD_EMAIL", "Enter a valid email address.", 422)
    try:
        user = await auth.create_user(db, data, "member", email, data.password)
    except IntegrityError as error:
        raise ShopError("EMAIL_TAKEN", "An account with this email already exists. Log in instead.", 409) from error
    _set_cookie(response, await auth.issue_token(db, user.id, "web", "Website"))
    return auth.describe_user(user)


@router.post("/auth/login")
async def login(data: LoginIn, request: Request, response: Response, db: Db) -> ProfileOut:
    email = data.email.strip().lower()
    login_limit.check(f"{_caller(request)}|{email}")
    user = await db.scalar(select(auth.User).where(auth.User.email == email))
    if not auth.verify_password(user.password_hash if user else None, data.password):
        raise ShopError("WRONG_LOGIN", "That email and password do not match.", 401)
    _set_cookie(response, await auth.issue_token(db, user.id, "web", "Website"))
    return auth.describe_user(user)


@router.post("/auth/logout")
async def logout(request: Request, response: Response, db: Db) -> dict:
    row = await auth.token_row(db, request.cookies.get(auth.COOKIE))
    if row:
        row.revoked_at = now()
        await db.commit()
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: CurrentUser) -> ProfileOut:
    return auth.describe_user(user)


@router.get("/session")
async def session(request: Request, db: Db) -> ProfileOut | None:
    """What the website asks first: is anybody signed in? Nobody is a normal answer here, not an error."""
    row = await auth.token_row(db, request.cookies.get(auth.COOKIE))
    return auth.describe_user(await db.get(auth.User, row.user_id)) if row else None


@router.put("/me")
async def update_me(data: ProfileIn, user: CurrentUser, db: Db) -> ProfileOut:
    auth.apply_profile(user.profile, data)
    if data.name is not None:
        user.name = data.name.strip()
    await db.commit()
    wake(user.id)  # a new address changes the delivery time on the bill
    return auth.describe_user(user)


@router.get("/options")
async def options() -> dict:
    """Choices for the profile form."""
    return {"cities": {city: list(areas) for city, areas in AREAS.items()}, "allergens": list(ALLERGENS)}


# ---------------------------------------------------------------- demo accounts

DEMOS = {
    "veg": ProfileIn(name="Asha", diet="veg", allergens=["peanut"], city="Bengaluru", address="Indiranagar", budget=500),
    "nonveg": ProfileIn(name="Kabir", diet="nonveg", allergens=["shellfish"], city="Chennai", address="Adyar", budget=600),
    "jain": ProfileIn(name="Rhea", diet="jain", allergens=["gluten"], city="Mumbai", address="Bandra", budget=450),
}


class DemoIn(BaseModel):
    who: str = "veg"


@router.post("/auth/demo", status_code=201)
async def demo(data: DemoIn, request: Request, response: Response, db: Db) -> ProfileOut:
    """One click, no form. Makes a brand new person with a little sample history, so "the usual" has something to find."""
    demo_limit.check(_caller(request))
    user = await auth.create_user(db, DEMOS.get(data.who, DEMOS["veg"]), "demo")
    await _add_sample_history(db, user)
    _set_cookie(response, await auth.issue_token(db, user.id, "web", "Demo"))
    return auth.describe_user(user)


async def _add_sample_history(db, user) -> None:
    found = await search(db, user, query="lunch", limit=2)
    picks = [(r.restaurant_id, r.matching_dishes[0]) for r in found.results if r.matching_dishes]
    for i, (restaurant_id, card) in enumerate([picks[0], picks[-1], picks[0]] if picks else []):
        dish = await db.get(Dish, card.dish_id)
        placed = now() - timedelta(days=9 - 3 * i, hours=2)
        schedule = make_schedule(placed, dish.prep_minutes, card.eta_minutes)
        steps = {"PLACED": 0, "ACCEPTED": 1, "PREPARING": 2, "OUT_FOR_DELIVERY": dish.prep_minutes, "DELIVERED": card.eta_minutes}
        db.add(
            Order(
                user_id=user.id, restaurant_id=restaurant_id, confirmation_id=f"sample_{new_id()}", status="DELIVERED",
                total=dish.price, address=f"{user.profile.address}, {user.profile.city}", eta_minutes=card.eta_minutes,
                placed_at=placed, schedule=schedule,
                items=[OrderItem(dish_id=dish.id, name=dish.name, price=dish.price, quantity=1)],
                events=[OrderEvent(status=s, at=placed + timedelta(minutes=m)) for s, m in steps.items()],
            )
        )  # fmt: skip
    await db.commit()


# ---------------------------------------------------------------- the token our graders use


class EvalProfile(ProfileIn):
    diet: str | None = "nonveg"


@router.post("/eval/token", tags=["eval"])
async def eval_token(profile: EvalProfile, db: Db) -> dict:
    """Creates a fresh user with this profile and returns a bearer token for /mcp and the REST API."""
    user = await auth.create_user(db, profile, "eval")
    token = await auth.issue_token(db, user.id, "eval", "Automated test")
    return {"token": token, "user_id": user.id, "mcp_url": f"{settings.base_url}/mcp", "profile": auth.describe_user(user)}


# ---------------------------------------------------------------- tokens for MCP clients


class TokenIn(BaseModel):
    label: str = Field(default="My assistant", max_length=60)


@router.get("/tokens")
async def list_tokens(user: CurrentUser, db: Db) -> list[dict]:
    rows = await db.scalars(
        select(AccessToken)
        .where(AccessToken.user_id == user.id, AccessToken.kind.in_(("mcp", "oauth")), AccessToken.revoked_at.is_(None))
        .order_by(AccessToken.created_at.desc())
    )
    return [
        {"id": r.id, "label": r.label, "created_at": r.created_at, "expires_at": r.expires_at} for r in rows if r.expires_at > now()
    ]


@router.post("/tokens", status_code=201)
async def create_token(data: TokenIn, user: CurrentUser, db: Db) -> dict:
    token = await auth.issue_token(db, user.id, "mcp", data.label.strip() or "My assistant")
    return {"token": token, "mcp_url": f"{settings.base_url}/mcp"}


@router.delete("/tokens/{token_id}")
async def revoke_token(token_id: str, user: CurrentUser, db: Db) -> dict:
    await db.execute(
        update(AccessToken).where(AccessToken.id == token_id, AccessToken.user_id == user.id).values(revoked_at=now())
    )
    await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- consent page


class ConsentIn(BaseModel):
    allow: bool


@router.get("/connect/{request_id}")
async def connect_details(request_id: str) -> dict:
    return await oauth.consent_details(request_id)


@router.post("/connect/{request_id}")
async def connect_answer(request_id: str, data: ConsentIn, user: CurrentUser) -> dict:
    return {"redirect_to": await oauth.answer_consent(request_id, user, data.allow)}


# ---------------------------------------------------------------- what the guardrails stopped


@router.get("/safety/log")
async def safety_log(user: CurrentUser, db: Db) -> list[dict]:
    rows = await db.scalars(
        select(GuardrailEvent).where(GuardrailEvent.user_id == user.id).order_by(GuardrailEvent.at.desc()).limit(30)
    )
    return [{"code": r.code, "message": r.message, "at": r.at} for r in rows]
