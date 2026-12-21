"""Owner-scoped user profile and delivery address management endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_current_auth, get_request_id
from app.db.base import utc_now
from app.db.session import get_db
from app.models.entities import OrderConfirmation, UserAddress, UserProfile
from app.schemas.api import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
    ProfileResponse,
    ProfileUpdateRequest,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/api/me", tags=["profile"])


def _to_profile_response(auth: AuthContext, profile: UserProfile) -> ProfileResponse:
    return ProfileResponse(
        user_id=auth.user_id,
        email=auth.email,
        full_name=profile.full_name,
        diet=profile.diet,
        allergens=list(profile.allergens),
        city=profile.city,
        budget_inr=(profile.budget_paise // 100) if profile.budget_paise is not None else None,
        budget_paise=profile.budget_paise,
        is_eval_user=auth.is_eval_user,
        updated_at=profile.updated_at,
    )


def _to_address_response(addr: UserAddress) -> AddressResponse:
    return AddressResponse(
        id=addr.id,
        label=addr.label,
        address_line=addr.address_line,
        city=addr.city,
        lat=addr.lat,
        lng=addr.lng,
        is_default=addr.is_default,
        created_at=addr.created_at,
    )


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Return strictly the authenticated user's profile."""
    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == auth.user_id))
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")
    return _to_profile_response(auth, profile)


@router.put("/profile", response_model=ProfileResponse)
async def update_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Update authenticated user's diet, normalized allergens, city, name, or budget."""
    profile = (
        await db.execute(
            select(UserProfile).where(UserProfile.user_id == auth.user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "full_name" in updates and updates["full_name"] is not None:
        profile.full_name = updates["full_name"]
    if "diet" in updates and updates["diet"] is not None:
        profile.diet = updates["diet"]
    if "allergens" in updates and updates["allergens"] is not None:
        profile.allergens = updates["allergens"]
    if "city" in updates and updates["city"] is not None:
        profile.city = updates["city"]
    if "budget" in updates:
        profile.budget_paise = updates["budget"] * 100 if updates["budget"] is not None else None

    profile.updated_at = utc_now()

    # Safety: if diet, allergens, or budget changed, invalidate active order confirmations!
    if any(k in updates for k in ("diet", "allergens", "budget")):
        await db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.user_id == auth.user_id,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.invalidated_at.is_(None),
            )
            .values(invalidated_at=utc_now(), invalidation_reason="PROFILE_UPDATED")
        )

    await record_audit_event(
        db,
        request_id=get_request_id(request),
        user_id=auth.user_id,
        action="profile.update",
        resource_type="user_profile",
        resource_id=str(auth.user_id),
        outcome="ALLOW",
        details={"updated_fields": sorted(updates.keys())},
    )
    await db.commit()
    await db.refresh(profile)
    return _to_profile_response(auth, profile)


@router.get("/addresses", response_model=list[AddressResponse])
async def list_addresses(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[AddressResponse]:
    """List only delivery addresses owned by the authenticated user."""
    rows = (
        (
            await db.execute(
                select(UserAddress)
                .where(UserAddress.user_id == auth.user_id)
                .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return [_to_address_response(row) for row in rows]


@router.post("/addresses", response_model=AddressResponse, status_code=status.HTTP_201_CREATED)
async def create_address(
    payload: AddressCreateRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AddressResponse:
    """Create a validated owner-scoped delivery address."""
    existing_default = (
        await db.execute(
            select(UserAddress.id).where(
                UserAddress.user_id == auth.user_id,
                UserAddress.is_default.is_(True),
            )
        )
    ).first()
    make_default = payload.is_default or existing_default is None

    if make_default and existing_default is not None:
        await db.execute(
            update(UserAddress)
            .where(UserAddress.user_id == auth.user_id, UserAddress.is_default.is_(True))
            .values(is_default=False)
        )

    addr = UserAddress(
        user_id=auth.user_id,
        label=payload.label,
        address_line=payload.address_line,
        city=payload.city,
        lat=payload.lat,
        lng=payload.lng,
        is_default=make_default,
    )
    db.add(addr)
    await db.commit()
    await db.refresh(addr)
    return _to_address_response(addr)


@router.put("/addresses/{address_id}", response_model=AddressResponse)
async def update_address(
    address_id: UUID,
    payload: AddressUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AddressResponse:
    """Update an owned delivery address (returns 404 for unknown or foreign IDs)."""
    addr = (
        await db.execute(
            select(UserAddress)
            .where(UserAddress.id == address_id, UserAddress.user_id == auth.user_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if addr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found.")

    updates = payload.model_dump(exclude_unset=True)
    if updates.get("is_default") is True:
        await db.execute(
            update(UserAddress)
            .where(
                UserAddress.user_id == auth.user_id,
                UserAddress.id != address_id,
                UserAddress.is_default.is_(True),
            )
            .values(is_default=False)
        )
        addr.is_default = True
    elif updates.get("is_default") is False:
        addr.is_default = False

    for field in ("label", "address_line", "city", "lat", "lng"):
        if field in updates and updates[field] is not None:
            setattr(addr, field, updates[field])

    # Invalidate open confirmations bound to this address
    await db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == auth.user_id,
            OrderConfirmation.address_id == address_id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=utc_now(), invalidation_reason="ADDRESS_UPDATED")
    )

    await db.commit()
    await db.refresh(addr)
    return _to_address_response(addr)


@router.delete("/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_address(
    address_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Delete an owned delivery address (uniform 404 for foreign IDs)."""
    addr = (
        await db.execute(
            select(UserAddress).where(
                UserAddress.id == address_id, UserAddress.user_id == auth.user_id
            )
        )
    ).scalar_one_or_none()
    if addr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Address not found.")

    await db.delete(addr)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
