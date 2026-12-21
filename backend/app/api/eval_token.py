"""Mandatory evaluation token endpoint: POST /api/eval/token."""

import secrets
import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import enforce_rate_limit, get_request_id
from app.core.config import Settings, get_settings
from app.core.policies import SUPPORTED_CITY_CENTROIDS
from app.core.security import create_jwt, hash_password
from app.db.session import get_db
from app.models.entities import Cart, User, UserAddress, UserProfile, UserSession
from app.schemas.api import EvalTokenRequest, EvalTokenResponse
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
async def create_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EvalTokenResponse:
    """Create a fresh isolated eval user and return a real bearer JWT (no extra API key needed)."""
    enforce_rate_limit(
        request, bucket="eval:token", limit=settings.rate_limit_eval_per_minute, settings=settings
    )
    req_id = get_request_id(request)

    unique_tag = uuid.uuid4().hex
    user = User(
        email=f"eval+{unique_tag}@eval.twiggy.local",
        # Unguessable random Argon2id password — eval accounts authenticate solely via bearer JWT
        password_hash=hash_password(secrets.token_urlsafe(32) + "A1!"),
        is_eval_user=True,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    lat, lng = SUPPORTED_CITY_CENTROIDS[payload.city]
    db.add(
        UserProfile(
            user_id=user.id,
            full_name=f"Eval User {unique_tag[:8]}",
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city,
            budget_paise=payload.budget * 100 if payload.budget is not None else None,
        )
    )
    db.add(
        UserAddress(
            user_id=user.id,
            label="Eval Default",
            address_line=f"{payload.city} Central",
            city=payload.city,
            lat=lat,
            lng=lng,
            is_default=True,
        )
    )
    db.add(Cart(user_id=user.id, version=1))

    token, jti, expires_at = create_jwt(
        settings=settings,
        user_id=user.id,
        token_type="eval",
        extra_claims={"is_eval": True},
    )
    db.add(
        UserSession(
            user_id=user.id,
            token_jti=jti,
            token_type="eval",
            expires_at=expires_at,
        )
    )

    await record_audit_event(
        db,
        request_id=req_id,
        user_id=user.id,
        action="eval.token_created",
        resource_type="user",
        resource_id=str(user.id),
        outcome="ALLOW",
        details={
            "diet": payload.diet.value,
            "allergens": payload.allergens,
            "city": payload.city,
            "has_budget": payload.budget is not None,
        },
    )
    await db.commit()
    return EvalTokenResponse(token=token)
