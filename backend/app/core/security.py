"""Password hashing (Argon2id) and JWT token helpers."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import jwt
from app.core.config import Settings
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

TokenKind = Literal["access", "refresh", "eval"]

# OWASP-aligned Argon2id parameters
_hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash in constant time."""
    try:
        return _hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True if stored Argon2id hash parameters should be upgraded."""
    return _hasher.check_needs_rehash(password_hash)


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of an opaque or JWT refresh token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_jti() -> str:
    """Generate a high-entropy unique token identifier (jti)."""
    return secrets.token_urlsafe(24)


def generate_confirmation_token() -> str:
    """Generate an opaque high-entropy single-use order confirmation token."""
    return f"conf_{secrets.token_urlsafe(32)}"


def create_jwt(
    *,
    settings: Settings,
    user_id: UUID,
    token_type: TokenKind,
    jti: str | None = None,
    expires_delta: timedelta | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Sign a JWT and return (token, jti, expires_at_utc)."""
    now = datetime.now(UTC)
    if expires_delta is None:
        if token_type == "access":
            expires_delta = timedelta(minutes=settings.jwt_access_token_expire_minutes)
        elif token_type == "refresh":
            expires_delta = timedelta(days=settings.jwt_refresh_token_expire_days)
        else:
            expires_delta = timedelta(minutes=settings.jwt_eval_token_expire_minutes)

    exp = now + expires_delta
    token_jti = jti or generate_jti()
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "jti": token_jti,
        "typ": token_type,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if extra_claims:
        for key, value in extra_claims.items():
            if key in {"sub", "jti", "typ", "iat", "exp"}:
                raise ValueError(f"Refusing to override reserved JWT claim: {key}")
            payload[key] = value

    encoded = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return encoded, token_jti, exp


def decode_jwt(
    token: str,
    *,
    settings: Settings,
    expected_types: set[TokenKind],
) -> dict[str, Any]:
    """Decode and strictly validate JWT signature, algorithm, expiration, and type."""
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "iat", "sub", "jti", "typ"]},
    )
    if payload.get("typ") not in expected_types:
        raise jwt.InvalidTokenError("Unexpected token type.")
    # Ensure sub is a valid UUID string
    UUID(str(payload["sub"]))
    return payload
