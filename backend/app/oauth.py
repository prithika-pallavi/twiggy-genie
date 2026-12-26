"""Sign in for MCP clients that cannot be given a token by hand, such as Claude and ChatGPT connectors.

The user pastes only the server address into the assistant. The assistant registers itself, sends the user to our
consent page, and swaps a one-time code for a token. The MCP SDK handles the protocol (PKCE, redirects, errors).
This file only stores things and issues our normal access tokens.
"""

import secrets
import time
from datetime import timedelta

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import delete, select, update

from app.auth import LIFETIME_DAYS, hash_token, issue_token, token_row
from app.commerce.errors import ShopError
from app.config import settings
from app.db import SessionLocal
from app.models import AccessToken as TokenRow
from app.models import OAuthClient, OAuthGrant, User, now


async def _save(secret: str, kind: str, client_id: str, user_id: str | None, data: dict, lifetime: timedelta) -> None:
    async with SessionLocal() as db:
        db.add(
            OAuthGrant(
                key_hash=hash_token(secret), kind=kind, client_id=client_id, user_id=user_id, data=data,
                expires_at=now() + lifetime,
            )
        )  # fmt: skip
        await db.commit()


async def _load(secret: str, kind: str, client_id: str | None = None) -> OAuthGrant | None:
    async with SessionLocal() as db:
        grant = await db.get(OAuthGrant, hash_token(secret))
    if grant is None or grant.kind != kind or grant.expires_at <= now() or client_id not in (None, grant.client_id):
        return None
    return grant


async def _use_once(secret: str) -> bool:
    """Delete the row and report whether we were the one who deleted it. A replayed code gets False."""
    async with SessionLocal() as db:
        result = await db.execute(delete(OAuthGrant).where(OAuthGrant.key_hash == hash_token(secret)))
        await db.commit()
        return result.rowcount == 1


class TwiggyOAuth(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        async with SessionLocal() as db:
            row = await db.get(OAuthClient, client_id)
        return OAuthClientInformationFull.model_validate(row.info) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        async with SessionLocal() as db:
            db.add(OAuthClient(client_id=client_info.client_id, info=client_info.model_dump(mode="json", exclude_none=True)))
            await db.commit()

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """Park the request and send the user to our own consent page."""
        request_id = secrets.token_urlsafe(24)
        await _save(request_id, "request", client.client_id, None, params.model_dump(mode="json"), timedelta(minutes=10))
        return f"{settings.base_url}/connect?request={request_id}"

    async def load_authorization_code(self, client: OAuthClientInformationFull, code: str) -> AuthorizationCode | None:
        grant = await _load(code, "code", client.client_id)
        if grant is None:
            return None
        return AuthorizationCode(
            code=code, client_id=client.client_id, subject=grant.user_id, expires_at=grant.expires_at.timestamp(),
            scopes=grant.data.get("scopes") or ["order"], code_challenge=grant.data["code_challenge"],
            redirect_uri=grant.data["redirect_uri"], resource=grant.data.get("resource"),
            redirect_uri_provided_explicitly=grant.data["redirect_uri_provided_explicitly"],
        )  # fmt: skip

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, code: AuthorizationCode) -> OAuthToken:
        if not await _use_once(code.code):
            raise TokenError("invalid_grant", "This code was already used.")
        return await self._tokens(client, code.subject, code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        grant = await _load(refresh_token, "refresh", client.client_id)
        if grant is None:
            return None
        return RefreshToken(
            token=refresh_token, client_id=client.client_id, scopes=grant.data["scopes"], subject=grant.user_id,
            expires_at=int(grant.expires_at.timestamp()),
        )  # fmt: skip

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        if not await _use_once(refresh_token.token):
            raise TokenError("invalid_grant", "This refresh token was already used.")
        return await self._tokens(client, refresh_token.subject, scopes or refresh_token.scopes)

    async def _tokens(self, client: OAuthClientInformationFull, user_id: str, scopes: list[str]) -> OAuthToken:
        async with SessionLocal() as db:
            access = await issue_token(db, user_id, "oauth", client.client_name or "MCP client")
        refresh = "twr_" + secrets.token_urlsafe(32)
        await _save(refresh, "refresh", client.client_id, user_id, {"scopes": scopes}, timedelta(days=60))
        return OAuthToken(
            access_token=access, refresh_token=refresh, scope=" ".join(scopes), expires_in=LIFETIME_DAYS["oauth"] * 86400
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        async with SessionLocal() as db:
            row = await token_row(db, token)
        if row is None:
            return None
        return AccessToken(token=token, client_id=row.kind, scopes=["order"], subject=row.user_id, expires_at=int(time.time()) + 60)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        async with SessionLocal() as db:
            await db.execute(update(TokenRow).where(TokenRow.token_hash == hash_token(token.token)).values(revoked_at=now()))
            await db.execute(delete(OAuthGrant).where(OAuthGrant.key_hash == hash_token(token.token)))
            await db.commit()


# ---------------------------------------------------------------- used by our consent page


async def consent_details(request_id: str) -> dict:
    grant = await _load(request_id, "request")
    if grant is None:
        raise ShopError("LINK_EXPIRED", "This sign in link has expired. Go back to your assistant and connect again.", 404)
    async with SessionLocal() as db:
        client = await db.scalar(select(OAuthClient).where(OAuthClient.client_id == grant.client_id))
    redirect = grant.data["redirect_uri"]
    return {"client_name": (client.info.get("client_name") if client else None) or "An MCP client", "redirect_uri": redirect}


async def answer_consent(request_id: str, user: User, allow: bool) -> str:
    """Called when the user presses Allow or Deny. Returns the address to send their browser to."""
    grant = await _load(request_id, "request")
    if grant is None or not await _use_once(request_id):
        raise ShopError("LINK_EXPIRED", "This sign in link has expired. Go back to your assistant and connect again.", 404)
    redirect, state = grant.data["redirect_uri"], grant.data.get("state")
    if not allow:
        return construct_redirect_uri(redirect, error="access_denied", state=state)
    code = secrets.token_urlsafe(32)
    await _save(code, "code", grant.client_id, user.id, grant.data, timedelta(minutes=5))
    return construct_redirect_uri(redirect, code=code, state=state)
