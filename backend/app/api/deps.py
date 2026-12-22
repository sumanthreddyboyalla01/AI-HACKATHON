"""Shared FastAPI dependencies: JWT authentication, session revocation, and rate limits."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.core.security import decode_jwt
from app.db.session import get_db
from app.models.entities import User, UserSession

_bearer = HTTPBearer(auto_error=False)
_AUTH_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired authentication credentials.",
    headers={"WWW-Authenticate": "Bearer"},
)


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Verified identity extracted strictly from the bearer JWT and DB session."""

    user_id: UUID
    email: str
    is_eval_user: bool
    token_jti: str
    token_type: str


def get_request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


def get_client_ip(request: Request) -> str:
    """Trust X-Forwarded-For ONLY when peer IP is in configured trusted_proxy_ips (TG-08)."""
    peer = request.client.host if request.client else "unknown"
    trusted = get_settings().trusted_proxy_ip_set
    if peer in trusted:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return peer


def enforce_rate_limit(
    request: Request,
    *,
    bucket: str,
    limit: int,
    window_seconds: int = 60,
    settings: Settings,
) -> None:
    """Raise HTTP 429 with Retry-After when sliding-window limit is exceeded."""
    if not settings.rate_limit_enabled:
        return
    key = f"{bucket}:{get_client_ip(request)}"
    allowed, retry_after = rate_limiter.check(key, limit=limit, window_seconds=window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please slow down and try again.",
            headers={"Retry-After": str(retry_after)},
        )


async def get_current_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    """Authenticate an access or eval Bearer JWT and verify it is not revoked."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _AUTH_ERROR

    try:
        payload = decode_jwt(
            credentials.credentials,
            settings=settings,
            expected_types={"access", "eval"},
        )
    except (jwt.PyJWTError, ValueError) as exc:
        raise _AUTH_ERROR from exc

    user_id = UUID(str(payload["sub"]))
    jti = str(payload["jti"])
    token_type = str(payload["typ"])

    now = datetime.now(UTC)
    stmt = (
        select(User, UserSession)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            UserSession.token_jti == jti,
            UserSession.token_type == token_type,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise _AUTH_ERROR

    user, _session = row
    return AuthContext(
        user_id=user.id,
        email=user.email,
        is_eval_user=user.is_eval_user,
        token_jti=jti,
        token_type=token_type,
    )
