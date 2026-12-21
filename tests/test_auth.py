"""Authentication, Argon2id, JWT, refresh rotation, logout, and rate-limit tests."""

from datetime import timedelta

import jwt
import pytest
from app.core.config import Settings, get_settings
from app.core.security import create_jwt, verify_password
from app.models.entities import User
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

SIGNUP_PAYLOAD = {
    "email": "alice@example.com",
    "password": "StrongPassword123",
    "full_name": "Alice Tester",
    "diet": "veg",
    "allergens": ["Peanuts", "Milk"],
    "city": "Bangalore",
    "budget": 500,
}


@pytest.mark.asyncio
async def test_signup_hashes_password_argon2id_and_creates_isolated_records(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    res = await client.post("/api/auth/signup", json=SIGNUP_PAYLOAD)
    assert res.status_code == 201, res.text
    tokens = res.json()
    assert tokens["token_type"] == "bearer"
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    user = (
        await db_session.execute(select(User).where(User.email == "alice@example.com"))
    ).scalar_one()
    assert user.password_hash.startswith("$argon2id$")
    assert user.password_hash != SIGNUP_PAYLOAD["password"]
    assert verify_password(SIGNUP_PAYLOAD["password"], user.password_hash) is True
    assert verify_password("WrongPassword123", user.password_hash) is False

    # Verify normalized profile via authenticated request
    prof = await client.get(
        "/api/me/profile", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert prof.status_code == 200
    body = prof.json()
    assert body["diet"] == "veg"
    assert body["allergens"] == ["dairy", "peanut"]
    assert body["city"] == "Bengaluru"
    assert body["budget_inr"] == 500
    assert body["budget_paise"] == 50000
    assert body["is_eval_user"] is False


@pytest.mark.asyncio
async def test_duplicate_account_registration_returns_generic_409(
    client: AsyncClient,
) -> None:
    r1 = await client.post("/api/auth/signup", json=SIGNUP_PAYLOAD)
    assert r1.status_code == 201
    r2 = await client.post(
        "/api/auth/signup", json={**SIGNUP_PAYLOAD, "email": "ALICE@example.com"}
    )
    assert r2.status_code == 409
    assert "alice" not in r2.json()["detail"].lower()


@pytest.mark.asyncio
async def test_login_valid_and_generic_invalid_credentials(client: AsyncClient) -> None:
    await client.post("/api/auth/signup", json=SIGNUP_PAYLOAD)

    ok = await client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "StrongPassword123"},
    )
    assert ok.status_code == 200
    assert ok.json()["access_token"]

    bad_pw = await client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword123"},
    )
    bad_email = await client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword123"},
    )
    assert bad_pw.status_code == 401
    assert bad_email.status_code == 401
    # Generic error message must not leak account existence
    assert (
        bad_pw.json()["detail"]
        == bad_email.json()["detail"]
        == "Invalid email or password."
    )


@pytest.mark.asyncio
async def test_expired_and_tampered_jwts_rejected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    r = await client.post("/api/auth/signup", json=SIGNUP_PAYLOAD)
    assert r.status_code == 201
    valid_access = r.json()["access_token"]
    user = (
        await db_session.execute(select(User).where(User.email == "alice@example.com"))
    ).scalar_one()
    settings = get_settings()

    # 1. Missing bearer token
    assert (await client.get("/api/me/profile")).status_code == 401

    # 2. Tampered signature
    parts = valid_access.split(".")
    tampered = f"{parts[0]}.{parts[1]}.{'A' * len(parts[2])}"
    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {tampered}"}
        )
    ).status_code == 401

    # 3. Unsigned alg:none token
    none_token = jwt.encode(
        {
            "sub": str(user.id),
            "jti": "fakejti",
            "typ": "access",
            "iat": 1,
            "exp": 9999999999,
        },
        key="",
        algorithm="none",
    )
    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {none_token}"}
        )
    ).status_code == 401

    # 4. Expired token
    expired_token, _, _ = create_jwt(
        settings=settings,
        user_id=user.id,
        token_type="access",
        expires_delta=timedelta(seconds=-10),
    )
    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {expired_token}"}
        )
    ).status_code == 401

    # 5. Refresh token cannot be used as access token
    refresh_tok = r.json()["refresh_token"]
    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {refresh_tok}"}
        )
    ).status_code == 401


@pytest.mark.asyncio
async def test_refresh_rotation_and_reuse_detection_revokes_family(
    client: AsyncClient,
) -> None:
    signup = await client.post("/api/auth/signup", json=SIGNUP_PAYLOAD)
    assert signup.status_code == 201
    old_refresh = signup.json()["refresh_token"]

    rotated = await client.post(
        "/api/auth/refresh", json={"refresh_token": old_refresh}
    )
    assert rotated.status_code == 200
    new_access = rotated.json()["access_token"]
    new_refresh = rotated.json()["refresh_token"]
    assert new_refresh != old_refresh

    # New access works
    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {new_access}"}
        )
    ).status_code == 200

    # Reusing the old refresh token MUST fail AND revoke the entire family!
    reused = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert reused.status_code == 401

    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {new_access}"}
        )
    ).status_code == 401
    assert (
        await client.post("/api/auth/refresh", json={"refresh_token": new_refresh})
    ).status_code == 401


@pytest.mark.asyncio
async def test_logout_revokes_access_and_refresh_tokens(client: AsyncClient) -> None:
    signup = await client.post("/api/auth/signup", json=SIGNUP_PAYLOAD)
    access = signup.json()["access_token"]
    refresh = signup.json()["refresh_token"]

    res = await client.post(
        "/api/auth/logout",
        json={"refresh_token": refresh},
        headers={"Authorization": f"Bearer {access}"},
    )
    assert res.status_code == 200

    assert (
        await client.get(
            "/api/me/profile", headers={"Authorization": f"Bearer {access}"}
        )
    ).status_code == 401
    assert (
        await client.post("/api/auth/refresh", json={"refresh_token": refresh})
    ).status_code == 401


@pytest.mark.asyncio
async def test_login_rate_limiting_returns_429_with_retry_after(
    client: AsyncClient,
) -> None:
    settings = get_settings()
    statuses = []
    for _ in range(settings.rate_limit_auth_per_minute + 2):
        res = await client.post(
            "/api/auth/login",
            json={"email": "ratelimit@example.com", "password": "BadPassword123"},
        )
        statuses.append(res.status_code)
    assert 429 in statuses
    assert res.headers.get("Retry-After") is not None


def test_config_rejects_placeholder_or_short_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://u:p@localhost:5432/db",
            jwt_secret_key="REPLACE_WITH_AT_LEAST_32_RANDOM_CHARS_GENERATED_SECURELY",
        )
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://u:p@localhost:5432/db",
            jwt_secret_key="too-short",
        )
