"""Transport-level Bearer JWT authentication ASGI wrapper for /mcp."""

import contextvars
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt
from sqlalchemy import select
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings
from app.core.security import decode_jwt
from app.db.session import get_session_factory
from app.models.entities import User, UserSession


@dataclass(frozen=True, slots=True)
class McpAuthContext:
    """Verified per-request MCP identity (strictly derived from Bearer token + DB session)."""

    user_id: UUID
    email: str
    is_eval_user: bool
    token_jti: str
    token_type: str
    request_id: str


_mcp_auth_var: contextvars.ContextVar[McpAuthContext | None] = contextvars.ContextVar(
    "twiggy_mcp_auth_context", default=None
)


def get_mcp_auth() -> McpAuthContext:
    """Return the verified McpAuthContext for the active tool call or raise."""
    ctx = _mcp_auth_var.get()
    if ctx is None:
        raise PermissionError("AUTH_REQUIRED: Missing verified MCP authentication context.")
    return ctx


async def _send_401(send: Send, *, code: str, message: str, request_id: str) -> None:
    body = json.dumps(
        {"error": {"code": code, "message": message}, "request_id": request_id}
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"www-authenticate", b'Bearer realm="twiggy-genie"'),
                (b"x-request-id", request_id.encode("ascii", errors="ignore")),
                (b"x-content-type-options", b"nosniff"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _extract_header(scope: Scope, target: bytes) -> str | None:
    for name, value in scope.get("headers") or ():
        if name.lower() == target:
            return value.decode("latin-1").strip()
    return None


class McpBearerAuthMiddleware:
    """Enforce Bearer JWT authentication on EVERY /mcp HTTP request (init, list, call)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        req_id = _extract_header(scope, b"x-request-id") or str(uuid.uuid4())
        auth_header = _extract_header(scope, b"authorization")
        if not auth_header:
            await _send_401(
                send,
                code="AUTH_REQUIRED",
                message="Authorization: Bearer <token> header is required for /mcp.",
                request_id=req_id,
            )
            return

        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            await _send_401(
                send,
                code="INVALID_TOKEN",
                message="Malformed Authorization header. Expected 'Bearer <token>'.",
                request_id=req_id,
            )
            return

        raw_token = parts[1].strip()
        settings = get_settings()
        try:
            payload = decode_jwt(
                raw_token,
                settings=settings,
                expected_types={"access", "eval"},
            )
            user_id = UUID(str(payload["sub"]))
            jti = str(payload["jti"])
            token_type = str(payload["typ"])
        except (jwt.PyJWTError, ValueError):
            await _send_401(
                send,
                code="INVALID_TOKEN",
                message="Invalid, expired, or unsupported authentication token.",
                request_id=req_id,
            )
            return

        now = datetime.now(UTC)
        factory = get_session_factory()
        async with factory() as db:
            row = (
                await db.execute(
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
            ).first()

        if row is None:
            await _send_401(
                send,
                code="INVALID_TOKEN",
                message="Authentication token is revoked, expired, or unknown.",
                request_id=req_id,
            )
            return

        user, _session = row
        ctx = McpAuthContext(
            user_id=user.id,
            email=user.email,
            is_eval_user=user.is_eval_user,
            token_jti=jti,
            token_type=token_type,
            request_id=req_id,
        )
        reset_token = _mcp_auth_var.set(ctx)
        try:
            await self.app(scope, receive, send)
        finally:
            _mcp_auth_var.reset(reset_token)
