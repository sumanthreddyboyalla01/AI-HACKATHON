"""Authentication routes: signup, login, rotating refresh, and logout."""

import uuid
from datetime import UTC, datetime

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, enforce_rate_limit, get_current_auth, get_request_id
from app.core.config import Settings, get_settings
from app.core.policies import SUPPORTED_CITY_CENTROIDS
from app.core.security import (
    create_jwt,
    decode_jwt,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)
from app.db.session import get_db
from app.models.entities import Cart, User, UserAddress, UserProfile, UserSession
from app.schemas.api import (
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshRequest,
    SignupRequest,
    TokenPairResponse,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Dummy Argon2id hash generated lazily to equalize login timing on unknown emails
_DUMMY_HASH: str | None = None


def _get_dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(uuid.uuid4().hex + "A1!")
    return _DUMMY_HASH


async def _issue_token_pair(
    db: AsyncSession,
    *,
    settings: Settings,
    user: User,
    family_id: uuid.UUID | None = None,
) -> TokenPairResponse:
    fam = family_id or uuid.uuid4()
    access_token, access_jti, access_exp = create_jwt(
        settings=settings, user_id=user.id, token_type="access"
    )
    refresh_token, refresh_jti, refresh_exp = create_jwt(
        settings=settings, user_id=user.id, token_type="refresh"
    )
    db.add(
        UserSession(
            user_id=user.id,
            family_id=fam,
            token_jti=access_jti,
            token_type="access",
            expires_at=access_exp,
        )
    )
    db.add(
        UserSession(
            user_id=user.id,
            family_id=fam,
            token_jti=refresh_jti,
            refresh_token_hash=hash_token(refresh_token),
            token_type="refresh",
            expires_at=refresh_exp,
        )
    )
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


@router.post("/signup", response_model=TokenPairResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    payload: SignupRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    """Register a new user, isolated profile, default city address, and empty cart."""
    enforce_rate_limit(
        request, bucket="auth:signup", limit=settings.rate_limit_auth_per_minute, settings=settings
    )
    req_id = get_request_id(request)
    email = payload.email.lower().strip()

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        is_eval_user=False,
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        await record_audit_event(
            db,
            request_id=req_id,
            action="auth.signup",
            outcome="DENY",
            reason_code="ACCOUNT_EXISTS",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to register with the provided credentials.",
        ) from exc

    lat, lng = SUPPORTED_CITY_CENTROIDS[payload.city]
    db.add(
        UserProfile(
            user_id=user.id,
            full_name=payload.full_name,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city,
            budget_paise=payload.budget * 100 if payload.budget is not None else None,
        )
    )
    db.add(
        UserAddress(
            user_id=user.id,
            label="Default",
            address_line=f"{payload.city} Central",
            city=payload.city,
            lat=lat,
            lng=lng,
            is_default=True,
        )
    )
    db.add(Cart(user_id=user.id, version=1))

    tokens = await _issue_token_pair(db, settings=settings, user=user)
    await record_audit_event(
        db,
        request_id=req_id,
        user_id=user.id,
        action="auth.signup",
        resource_type="user",
        resource_id=str(user.id),
        outcome="ALLOW",
    )
    await db.commit()
    return tokens


@router.post("/login", response_model=TokenPairResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    """Authenticate email + password with constant-time Argon2id check and generic errors."""
    enforce_rate_limit(
        request, bucket="auth:login", limit=settings.rate_limit_auth_per_minute, settings=settings
    )
    req_id = get_request_id(request)
    email = payload.email.lower().strip()

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        # Equalize timing to avoid email enumeration via latency side-channel
        verify_password(payload.password, _get_dummy_hash())
        await record_audit_event(
            db,
            request_id=req_id,
            action="auth.login",
            outcome="DENY",
            reason_code="INVALID_CREDENTIALS",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active or not verify_password(payload.password, user.password_hash):
        await record_audit_event(
            db,
            request_id=req_id,
            user_id=user.id,
            action="auth.login",
            outcome="DENY",
            reason_code="INVALID_CREDENTIALS",
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    tokens = await _issue_token_pair(db, settings=settings, user=user)
    await record_audit_event(
        db,
        request_id=req_id,
        user_id=user.id,
        action="auth.login",
        resource_type="user",
        resource_id=str(user.id),
        outcome="ALLOW",
    )
    await db.commit()
    return tokens


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh_tokens(
    payload: RefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    """Rotate refresh token strictly once; reuse revokes the entire session family."""
    enforce_rate_limit(
        request, bucket="auth:refresh", limit=settings.rate_limit_auth_per_minute, settings=settings
    )
    req_id = get_request_id(request)
    invalid_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        claims = decode_jwt(
            payload.refresh_token,
            settings=settings,
            expected_types={"refresh"},
        )
    except (jwt.PyJWTError, ValueError) as exc:
        raise invalid_exc from exc

    user_id = uuid.UUID(str(claims["sub"]))
    jti = str(claims["jti"])
    presented_hash = hash_token(payload.refresh_token)
    now = datetime.now(UTC)

    stmt = (
        select(UserSession)
        .where(
            UserSession.token_jti == jti,
            UserSession.user_id == user_id,
            UserSession.token_type == "refresh",
        )
        .with_for_update()
    )
    session_row = (await db.execute(stmt)).scalar_one_or_none()
    if session_row is None or session_row.refresh_token_hash != presented_hash:
        raise invalid_exc

    if session_row.revoked_at is not None:
        # Refresh token reuse detected — revoke entire session family!
        await db.execute(
            update(UserSession)
            .where(
                UserSession.family_id == session_row.family_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await record_audit_event(
            db,
            request_id=req_id,
            user_id=user_id,
            action="auth.refresh_reuse",
            outcome="DENY",
            reason_code="REFRESH_TOKEN_REUSE",
        )
        await db.commit()
        raise invalid_exc

    if session_row.expires_at <= now:
        raise invalid_exc

    user = (
        await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    ).scalar_one_or_none()
    if user is None:
        raise invalid_exc

    # Revoke old refresh token and mint fresh pair in same family
    new_tokens = await _issue_token_pair(
        db, settings=settings, user=user, family_id=session_row.family_id
    )
    new_claims = decode_jwt(new_tokens.refresh_token, settings=settings, expected_types={"refresh"})
    session_row.revoked_at = now
    session_row.replaced_by_jti = str(new_claims["jti"])

    await record_audit_event(
        db,
        request_id=req_id,
        user_id=user.id,
        action="auth.refresh",
        outcome="ALLOW",
    )
    await db.commit()
    return new_tokens


@router.post("/logout", response_model=MessageResponse)
async def logout(
    payload: LogoutRequest | None = None,
    request: Request = None,  # type: ignore[assignment]
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Revoke current access/eval token jti and optionally the accompanying refresh token."""
    now = datetime.now(UTC)
    req_id = get_request_id(request) if request is not None else "unknown"

    await db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == auth.user_id,
            UserSession.token_jti == auth.token_jti,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    if payload and payload.refresh_token:
        try:
            r_claims = decode_jwt(
                payload.refresh_token,
                settings=settings,
                expected_types={"refresh"},
            )
            if uuid.UUID(str(r_claims["sub"])) == auth.user_id:
                await db.execute(
                    update(UserSession)
                    .where(
                        UserSession.user_id == auth.user_id,
                        UserSession.token_jti == str(r_claims["jti"]),
                        UserSession.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
        except (jwt.PyJWTError, ValueError):
            pass  # Do not leak refresh validation errors on logout

    await record_audit_event(
        db,
        request_id=req_id,
        user_id=auth.user_id,
        action="auth.logout",
        outcome="ALLOW",
    )
    await db.commit()
    return MessageResponse(message="Logged out successfully.")
