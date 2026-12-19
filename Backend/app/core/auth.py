"""Auth0 token validation and request auth context."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, HTTPException, Request, Response, WebSocket, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import AsyncSessionLocal
from app.models import Team, User, UserRole

logger = logging.getLogger("acufy.auth")

# Routes that authenticate themselves (or need no authentication).
OPEN_PATHS = frozenset(
    {
        "/api/v1/twilio/webhook",
        "/unsubscribe",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
        "/openapi.json",
    }
)
OPEN_PATH_PREFIXES = ("/health",)

_USER_INFO_TTL_SECONDS = 600
_USER_INFO_MAX_ENTRIES = 1000
_jwks_clients: dict[str, jwt.PyJWKClient] = {}
_user_info_cache: dict[str, tuple[float, dict[str, Any]]] = {}


@dataclass(slots=True)
class AuthContext:
    user_id: str
    email: str
    team_id: UUID
    team_name: str
    role: str
    full_name: str | None
    auth_disabled: bool


def _is_open_path(path: str) -> bool:
    if path in OPEN_PATHS:
        return True
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in OPEN_PATH_PREFIXES)


async def auth_context_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Resolve auth context once per request and store it on request.state."""
    if request.method == "OPTIONS" or _is_open_path(request.url.path):
        return await call_next(request)

    try:
        request.state.auth_context = await resolve_request_auth_context(request)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    except Exception:
        # An outage is not an authentication failure, so do not report it as one.
        logger.exception("Could not resolve auth context")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "The service is temporarily unavailable. Please try again."},
        )

    return await call_next(request)


async def get_auth_context(request: Request) -> AuthContext:
    """Return the auth context already resolved by middleware."""
    context = getattr(request.state, "auth_context", None)
    if context is None:
        context = await resolve_request_auth_context(request)
        request.state.auth_context = context
    return context


async def resolve_request_auth_context(request: Request) -> AuthContext:
    """Resolve request auth from an Auth0 JWT, or the demo workspace when auth is disabled."""
    settings = get_settings()
    if settings.auth_disabled:
        return await _resolve_demo_auth_context()

    token = _bearer_token(request.headers.get("Authorization", ""))
    if token is None:
        raise _unauthorized("Missing bearer token.")

    claims = await _validate_auth0_token(token, settings)
    async with AsyncSessionLocal() as session:
        return await _auth_context_from_claims(claims, settings, session, token=token, auto_provision=True)


async def resolve_websocket_auth_context(websocket: WebSocket) -> AuthContext:
    """Resolve WebSocket auth. Browsers cannot set headers on a socket, so the token is a query param."""
    settings = get_settings()
    if settings.auth_disabled:
        return await _resolve_demo_auth_context()

    token = websocket.query_params.get("token") or _bearer_token(websocket.headers.get("Authorization", ""))
    if not token:
        raise _unauthorized("Missing WebSocket auth token.")

    claims = await _validate_auth0_token(token, settings)
    async with AsyncSessionLocal() as session:
        return await _auth_context_from_claims(claims, settings, session, token=token, auto_provision=False)


def requires_role(*roles: str) -> Callable[[AuthContext], AuthContext]:
    """Build a dependency that admits only the given roles."""
    allowed_roles = {UserRole(role).value for role in roles}

    def role_checker(auth: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if auth.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your role does not have access to this action.",
            )
        return auth

    return role_checker


def _bearer_token(header: str) -> str | None:
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


async def _resolve_demo_auth_context() -> AuthContext:
    """Use the seeded demo workspace when auth is disabled."""
    async with AsyncSessionLocal() as session:
        row = (
            await session.execute(
                select(User, Team)
                .join(Team, Team.id == User.team_id)
                .order_by(User.created_at, User.id)
                .limit(1)
            )
        ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Demo workspace not found. Run `python -m scripts.seed_demo_data` first.",
        )
    user, team = row
    return _build_context(user, team, auth_disabled=True)


def _build_context(user: User, team: Team, *, auth_disabled: bool) -> AuthContext:
    return AuthContext(
        user_id=str(user.id),
        email=user.email,
        team_id=user.team_id,
        team_name=team.name,
        role=UserRole(user.role).value,
        full_name=user.full_name,
        auth_disabled=auth_disabled,
    )


async def _validate_auth0_token(token: str, settings: Settings) -> dict[str, Any]:
    """Validate an Auth0 access token against the tenant's signing keys."""
    if not settings.auth0_domain or not settings.auth0_audience:
        logger.error("AUTH0_DOMAIN / AUTH0_AUDIENCE are not configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sign-in is not configured on the server.",
        )

    domain = settings.auth0_domain
    client = _jwks_clients.setdefault(domain, jwt.PyJWKClient(f"https://{domain}/.well-known/jwks.json", timeout=10))

    try:
        # PyJWKClient does blocking network I/O on a cache miss.
        signing_key = await asyncio.to_thread(client.get_signing_key_from_jwt, token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.auth0_audience,
            issuer=f"https://{domain}/",
            options={"require": ["exp", "sub"]},
        )
    except jwt.exceptions.PyJWKClientConnectionError as exc:
        logger.warning("Could not fetch Auth0 signing keys: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The sign-in service is unavailable. Please try again.",
        ) from exc
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("Your session has expired. Please sign in again.") from exc
    except jwt.PyJWTError as exc:
        logger.info("Rejected access token: %s", exc)
        raise _unauthorized("Invalid access token.") from exc


async def _resolve_verified_email(claims: dict[str, Any], settings: Settings, token: str) -> str:
    """Return the token holder's verified email address.

    Accounts are linked by email, so an unverified address must never be accepted:
    anyone could otherwise sign up with a colleague's address and join their team.
    """
    namespace = settings.auth0_claims_namespace
    email = claims.get(f"{namespace}/email") or claims.get("email")
    verified = claims.get(f"{namespace}/email_verified", claims.get("email_verified"))

    if not email or verified is None:
        profile = await _fetch_user_info(str(claims["sub"]), token, settings)
        email = profile.get("email")
        verified = profile.get("email_verified")

    if not email:
        raise _unauthorized("Your account has no email address.")
    if verified is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address, then sign in again.",
        )
    return str(email).strip().lower()


async def _fetch_user_info(subject: str, token: str, settings: Settings) -> dict[str, Any]:
    now = time.monotonic()
    cached = _user_info_cache.get(subject)
    if cached and cached[0] > now:
        return cached[1]

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"https://{settings.auth0_domain}/userinfo",
                headers={"Authorization": f"Bearer {token}"},
            )
            response.raise_for_status()
            profile = response.json()
    except httpx.HTTPError as exc:
        logger.warning("Auth0 userinfo lookup failed: %s", exc)
        raise _unauthorized("Could not confirm your email address with the sign-in service.") from exc

    # Only cache verified profiles, so verifying an address takes effect immediately.
    if profile.get("email_verified") is True:
        if len(_user_info_cache) >= _USER_INFO_MAX_ENTRIES:
            _user_info_cache.clear()
        _user_info_cache[subject] = (now + _USER_INFO_TTL_SECONDS, profile)
    return profile


async def _auth_context_from_claims(
    claims: dict[str, Any],
    settings: Settings,
    session: AsyncSession,
    *,
    token: str,
    auto_provision: bool,
) -> AuthContext:
    email = await _resolve_verified_email(claims, settings, token)
    user = await _find_user(session, email)

    if user is None:
        if not auto_provision:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Complete sign-in before opening a live connection.",
            )
        user = await _provision_user(session, claims, settings, email)

    team = await session.get(Team, user.team_id)
    if team is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your workspace no longer exists.")
    # The role always comes from our database, so revoking access takes effect at once.
    return _build_context(user, team, auth_disabled=False)


async def _find_user(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(func.lower(User.email) == email))


async def _provision_user(
    session: AsyncSession,
    claims: dict[str, Any],
    settings: Settings,
    email: str,
) -> User:
    """Create the user, plus a starter workspace unless an invited team is named in the token."""
    from app.services.seeding import seed_workspace

    full_name = str(claims.get("name") or email.split("@")[0])[:255]
    team = await _invited_team(session, claims.get(f"{settings.auth0_claims_namespace}/team_id"))
    is_new_team = team is None
    try:
        if team is None:
            team = Team(name=f"{full_name}'s Workspace"[:255], timezone="UTC")
            session.add(team)
            await session.flush()
        user = User(
            team_id=team.id,
            email=email,
            full_name=full_name,
            role=UserRole.ADMIN if is_new_team else UserRole.REP,
        )
        session.add(user)
        await session.flush()
        if is_new_team:
            await seed_workspace(session, team_id=team.id, owner=user)
        await session.commit()
    except IntegrityError:
        # Two first requests raced; the other one created the account.
        await session.rollback()
        existing = await _find_user(session, email)
        if existing is None:
            raise
        return existing

    logger.info("Provisioned user %s in team %s", user.id, team.id)
    return user


async def _invited_team(session: AsyncSession, team_claim: Any) -> Team | None:
    if not team_claim:
        return None
    try:
        return await session.get(Team, UUID(str(team_claim)))
    except ValueError:
        logger.warning("Ignoring malformed team_id claim")
        return None
