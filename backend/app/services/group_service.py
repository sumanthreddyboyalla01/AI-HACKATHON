"""Transactional collaborative group ordering service (Stage D).

Security invariants:
- Invite tokens are 32-byte CSPRNG strings stored strictly as SHA-256 hashes at rest.
- Host owns the group session, final cart, and final order (using host's delivery address).
- Participants never inherit host access, addresses, private profile data, or unrelated orders.
- Participants can modify ONLY their own contributions while the session is OPEN.
- Every contribution must satisfy BOTH the restaurant's open status, the host's mandatory safety
  policies, AND the participant's declared dietary/allergen restrictions.
- Any group edit increments `version`, emits a persisted `GroupEvent`, and invalidates any open
  `OrderConfirmation` so stale previews can never execute.
- Only the host may lock, revoke invites, authorize overrides, acknowledge >₹2,000, or check out.
"""

import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import CommerceError, ErrorCode
from app.core.policies import DietType, normalize_allergens
from app.core.security import generate_confirmation_token, hash_token
from app.db.base import utc_now
from app.models.entities import (
    Cart,
    Dish,
    DishSafetyMetadata,
    GroupCartItem,
    GroupEvent,
    GroupParticipant,
    GroupRole,
    GroupSession,
    GroupSessionStatus,
    Order,
    OrderConfirmation,
    OrderEvent,
    OrderItem,
    OrderStatus,
    Restaurant,
    UserAddress,
    UserProfile,
)
from app.services import order_service
from app.services.audit import record_audit_event
from app.services.eta import estimate_eta
from app.services.policy_engine import (
    assert_serviceable_city,
    compute_canonical_subtotal_paise,
    evaluate_dish_safety,
    resolve_effective_diet,
)


def _hash_invite_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _compute_group_snapshot_hash(
    *,
    group_id: UUID,
    group_version: int,
    restaurant_id: str,
    address_id: UUID,
    items: list[tuple[UUID, str, int, int]],
    members: list[tuple[UUID, str, list[str]]],
    total_paise: int,
) -> str:
    payload = {
        "group_id": str(group_id),
        "group_version": int(group_version),
        "restaurant_id": restaurant_id,
        "address_id": str(address_id),
        "total_paise": int(total_paise),
        "items": sorted(
            [
                {
                    "participant_id": str(pid),
                    "dish_id": did,
                    "qty": int(qty),
                    "unit_price_paise": int(price),
                }
                for pid, did, qty, price in items
            ],
            key=lambda x: (x["participant_id"], x["dish_id"]),
        ),
        "members": sorted(
            [
                {
                    "participant_id": str(pid),
                    "diet": diet,
                    "allergens": sorted(set(allg)),
                }
                for pid, diet, allg in members
            ],
            key=lambda x: x["participant_id"],
        ),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _record_event(db: AsyncSession, *, group: GroupSession, event_type: str, message: str) -> None:
    db.add(
        GroupEvent(
            group_id=group.id,
            event_type=event_type,
            message=message[:300],
            version=group.version,
        )
    )


async def _invalidate_group_confirmation(
    db: AsyncSession, group: GroupSession, reason: str
) -> None:
    if group.active_confirmation_id is not None:
        await db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.id == group.active_confirmation_id,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.invalidated_at.is_(None),
            )
            .values(invalidated_at=utc_now(), invalidation_reason=reason)
        )
        group.active_confirmation_id = None


async def _bump_version(
    db: AsyncSession, group: GroupSession, event_type: str, message: str
) -> None:
    group.version += 1
    group.updated_at = utc_now()
    await _invalidate_group_confirmation(db, group, f"GROUP_{event_type.upper()}")
    _record_event(db, group=group, event_type=event_type, message=message)


async def _load_active_member(
    db: AsyncSession, *, group_id: UUID, user_id: UUID
) -> GroupParticipant:
    member = (
        await db.execute(
            select(GroupParticipant).where(
                GroupParticipant.group_id == group_id,
                GroupParticipant.user_id == user_id,
                GroupParticipant.removed_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise CommerceError(
            ErrorCode.FORBIDDEN,
            "You are not an active member of this group order.",
            http_status=403,
        )
    return member


async def _lock_group(db: AsyncSession, group_id: UUID) -> GroupSession:
    group = (
        await db.execute(select(GroupSession).where(GroupSession.id == group_id).with_for_update())
    ).scalar_one_or_none()
    if group is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Group session not found.", http_status=404)
    return group


async def _serialize_group(
    db: AsyncSession, *, group: GroupSession, viewer_user_id: UUID
) -> dict[str, Any]:
    """Return ONLY permitted shared group data — never host address, email, or invite hash."""
    parts = (
        (
            await db.execute(
                select(GroupParticipant)
                .where(
                    GroupParticipant.group_id == group.id,
                    GroupParticipant.removed_at.is_(None),
                )
                .order_by(GroupParticipant.joined_at.asc())
            )
        )
        .scalars()
        .all()
    )
    part_map = {p.id: p for p in parts}
    viewer_role = next((p.role.value for p in parts if p.user_id == viewer_user_id), None)

    items = (
        await db.execute(
            select(GroupCartItem, Dish)
            .join(Dish, Dish.id == GroupCartItem.dish_id)
            .where(GroupCartItem.group_id == group.id)
            .order_by(GroupCartItem.updated_at.asc())
        )
    ).all()

    rest_info: dict[str, Any] | None = None
    if group.restaurant_id:
        rest = await db.get(Restaurant, group.restaurant_id)
        if rest:
            rest_info = {
                "id": rest.id,
                "name": rest.name,
                "city": rest.city,
                "cuisine": rest.cuisine,
                "is_open": rest.is_open,
            }

    item_views: list[dict[str, Any]] = []
    spend_by_part: dict[UUID, int] = {p.id: 0 for p in parts}
    total_paise = 0

    for g_item, dish in items:
        owner = part_map.get(g_item.participant_id)
        if owner is None:
            continue
        line_paise = dish.price_paise * g_item.quantity
        total_paise += line_paise
        spend_by_part[owner.id] = spend_by_part.get(owner.id, 0) + line_paise
        item_views.append(
            {
                "id": str(g_item.id),
                "participant_id": str(owner.id),
                "participant_name": owner.display_name,
                "is_mine": owner.user_id == viewer_user_id,
                "dish_id": dish.id,
                "dish_name": dish.name,
                "quantity": g_item.quantity,
                "unit_price_paise": dish.price_paise,
                "line_total_paise": line_paise,
                "veg_type": dish.veg_type.value,
                "jain_friendly": dish.jain_friendly,
            }
        )

    participant_views = [
        {
            "id": str(p.id),
            "display_name": p.display_name,
            "role": p.role.value,
            "diet": p.diet.value,
            "allergens": list(p.allergens),
            "is_me": p.user_id == viewer_user_id,
            "contribution_paise": spend_by_part.get(p.id, 0),
        }
        for p in parts
    ]

    now = utc_now()
    invite_active = bool(
        group.invite_token_hash
        and group.invite_revoked_at is None
        and group.invite_expires_at is not None
        and group.invite_expires_at > now
        and group.status == GroupSessionStatus.OPEN
    )

    return {
        "id": str(group.id),
        "title": group.title,
        "city": group.city,
        "status": group.status.value,
        "version": group.version,
        "viewer_role": viewer_role,
        "restaurant": rest_info,
        "budget_paise": group.budget_paise,
        "total_paise": total_paise,
        "exceeds_budget": bool(group.budget_paise is not None and total_paise > group.budget_paise),
        "invite_active": invite_active,
        "invite_expires_at": group.invite_expires_at.isoformat()
        if group.invite_expires_at
        else None,
        "has_active_preview": group.active_confirmation_id is not None,
        # Only host sees last_order_id to protect host order privacy
        "last_order_id": str(group.last_order_id)
        if viewer_role == GroupRole.HOST.value and group.last_order_id
        else None,
        "participants": participant_views,
        "items": item_views,
        "updated_at": group.updated_at.isoformat(),
    }


async def create_group_session(
    db: AsyncSession,
    *,
    host_user_id: UUID,
    title: str,
    budget_inr: int | None,
    restaurant_id: str | None = None,
    invite_ttl_minutes: int = 120,
) -> dict[str, Any]:
    host_profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == host_user_id))
    ).scalar_one()

    if restaurant_id:
        rest = await db.get(Restaurant, restaurant_id)
        if rest is None or not rest.is_open:
            raise CommerceError(
                ErrorCode.RESTAURANT_CLOSED,
                "Selected restaurant is unavailable or closed.",
                http_status=400,
            )
        assert_serviceable_city(
            restaurant_id=rest.id,
            restaurant_name=rest.name,
            restaurant_city=rest.city,
            delivery_city=host_profile.city,
        )

    raw_token = f"grp_{secrets.token_urlsafe(32)}"
    group = GroupSession(
        host_user_id=host_user_id,
        title=title.strip()[:120] or "Group Order",
        city=host_profile.city,
        restaurant_id=restaurant_id,
        invite_token_hash=_hash_invite_token(raw_token),
        invite_expires_at=utc_now() + timedelta(minutes=max(5, min(invite_ttl_minutes, 1440))),
        budget_paise=budget_inr * 100 if budget_inr is not None else host_profile.budget_paise,
        status=GroupSessionStatus.OPEN,
        version=1,
    )
    db.add(group)
    await db.flush()

    db.add(
        GroupParticipant(
            group_id=group.id,
            user_id=host_user_id,
            display_name=host_profile.full_name[:80],
            role=GroupRole.HOST,
            diet=host_profile.diet,
            allergens=normalize_allergens(list(host_profile.allergens)),
        )
    )
    _record_event(db, group=group, event_type="created", message=f"Group '{group.title}' opened.")
    await db.commit()
    await db.refresh(group)

    view = await _serialize_group(db, group=group, viewer_user_id=host_user_id)
    # Return raw invite token ONLY once on creation / regeneration (never stored in plaintext)
    view["invite_token"] = raw_token
    return view


async def regenerate_invite(
    db: AsyncSession, *, group_id: UUID, host_user_id: UUID, invite_ttl_minutes: int = 120
) -> dict[str, Any]:
    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may manage invites.", http_status=403
        )
    if group.status != GroupSessionStatus.OPEN:
        raise CommerceError(ErrorCode.INVALID_STATE, "Group is not open.", http_status=409)

    raw_token = f"grp_{secrets.token_urlsafe(32)}"
    group.invite_token_hash = _hash_invite_token(raw_token)
    group.invite_expires_at = utc_now() + timedelta(minutes=max(5, min(invite_ttl_minutes, 1440)))
    group.invite_revoked_at = None
    _record_event(db, group=group, event_type="invite_rotated", message="Invitation link rotated.")
    await db.commit()
    return {
        "group_id": str(group.id),
        "invite_token": raw_token,
        "invite_expires_at": group.invite_expires_at.isoformat(),
    }


async def revoke_invite(db: AsyncSession, *, group_id: UUID, host_user_id: UUID) -> dict[str, Any]:
    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may revoke invites.", http_status=403
        )
    group.invite_revoked_at = utc_now()
    _record_event(db, group=group, event_type="invite_revoked", message="Invitation link revoked.")
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=host_user_id)


async def join_group_by_invite(
    db: AsyncSession,
    *,
    invite_token: str,
    user_id: UUID,
    display_name: str,
    diet: DietType,
    allergens: list[str],
) -> dict[str, Any]:
    token_hash = _hash_invite_token(invite_token.strip())
    group = (
        await db.execute(
            select(GroupSession)
            .where(GroupSession.invite_token_hash == token_hash)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if group is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Invalid invitation link.", http_status=404)
    if group.invite_revoked_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "This invitation link has been revoked by the host.",
            http_status=410,
        )
    if group.invite_expires_at is None or group.invite_expires_at <= utc_now():
        raise CommerceError(
            ErrorCode.CONFIRMATION_EXPIRED,
            "This invitation link has expired.",
            http_status=410,
        )
    if group.status != GroupSessionStatus.OPEN:
        raise CommerceError(
            ErrorCode.INVALID_STATE,
            "This group session is no longer accepting participants.",
            http_status=409,
        )

    existing = (
        await db.execute(
            select(GroupParticipant).where(
                GroupParticipant.group_id == group.id,
                GroupParticipant.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    # TG-02: ALWAYS merge participant's authenticated saved profile with declared preferences!
    user_profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one()
    effective_diet = resolve_effective_diet(
        profile_diet=user_profile.diet,
        requested_diet=diet,
    )
    clean_name = display_name.strip()[:80] or "Guest"
    clean_allergens = normalize_allergens(list(user_profile.allergens) + list(allergens))

    if existing is not None:
        if existing.removed_at is not None:
            raise CommerceError(
                ErrorCode.FORBIDDEN,
                "You were removed from this group session by the host.",
                http_status=403,
            )
        existing.display_name = clean_name
        existing.diet = effective_diet
        existing.allergens = clean_allergens
    else:
        db.add(
            GroupParticipant(
                group_id=group.id,
                user_id=user_id,
                display_name=clean_name,
                role=GroupRole.PARTICIPANT,
                diet=effective_diet,
                allergens=clean_allergens,
            )
        )
    await _bump_version(db, group, "joined", f"{clean_name} joined the group.")
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=user_id)


async def list_my_groups(db: AsyncSession, *, user_id: UUID) -> list[dict[str, Any]]:
    rows = (
        (
            await db.execute(
                select(GroupSession)
                .join(GroupParticipant, GroupParticipant.group_id == GroupSession.id)
                .where(
                    GroupParticipant.user_id == user_id,
                    GroupParticipant.removed_at.is_(None),
                )
                .order_by(GroupSession.updated_at.desc())
                .limit(30)
            )
        )
        .scalars()
        .all()
    )
    return [await _serialize_group(db, group=g, viewer_user_id=user_id) for g in rows]


async def get_group_detail(
    db: AsyncSession, *, group_id: UUID, viewer_user_id: UUID
) -> dict[str, Any]:
    await _load_active_member(db, group_id=group_id, user_id=viewer_user_id)
    group = await db.get(GroupSession, group_id)
    if group is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Group session not found.", http_status=404)
    return await _serialize_group(db, group=group, viewer_user_id=viewer_user_id)


async def add_or_update_contribution(
    db: AsyncSession,
    *,
    group_id: UUID,
    user_id: UUID,
    dish_id: str,
    quantity: int,
) -> dict[str, Any]:
    if quantity < 1 or quantity > 50:
        raise CommerceError(
            ErrorCode.INVALID_QUANTITY, "Quantity must be between 1 and 50.", http_status=400
        )
    group = await _lock_group(db, group_id)
    if group.status != GroupSessionStatus.OPEN:
        raise CommerceError(
            ErrorCode.INVALID_STATE,
            "Group is locked or closed; contributions cannot be modified.",
            http_status=409,
        )
    member = await _load_active_member(db, group_id=group_id, user_id=user_id)
    host_profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == group.host_user_id))
    ).scalar_one()
    participant_profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one()

    dish_row = (
        await db.execute(
            select(Dish, DishSafetyMetadata)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.id == dish_id)
        )
    ).one_or_none()
    if dish_row is None:
        raise CommerceError(ErrorCode.NOT_FOUND, f"Dish '{dish_id}' not found.", http_status=404)
    dish, meta = dish_row
    rest = await db.get(Restaurant, dish.restaurant_id)
    if rest is None or not rest.is_open:
        raise CommerceError(
            ErrorCode.RESTAURANT_CLOSED,
            "Cannot add items from a closed restaurant.",
            http_status=409,
        )
    assert_serviceable_city(
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        restaurant_city=rest.city,
        delivery_city=group.city,
    )
    if group.restaurant_id is not None and group.restaurant_id != rest.id:
        raise CommerceError(
            ErrorCode.CART_RESTAURANT_CONFLICT,
            "All group contributions must come from the same restaurant.",
            http_status=409,
        )

    # TG-02: Enforce host + participant CURRENT saved profile + declared restrictions!
    combined_diet = resolve_effective_diet(
        profile_diet=resolve_effective_diet(
            profile_diet=host_profile.diet,
            requested_diet=participant_profile.diet,
        ),
        requested_diet=member.diet,
    )
    combined_allergens = normalize_allergens(
        list(host_profile.allergens) + list(participant_profile.allergens) + list(member.allergens)
    )
    safety = evaluate_dish_safety(
        dish_name=dish.name,
        dish_veg_type=dish.veg_type,
        dish_jain_friendly=dish.jain_friendly,
        dish_raw_allergens=list(dish.allergens),
        dish_inferred_allergens=list(meta.inferred_potential_allergens) if meta else None,
        dish_advisory_notes=list(meta.advisory_notes) if meta else None,
        user_diet=combined_diet,
        user_allergens=combined_allergens,
        restaurant_is_open=rest.is_open,
    )
    if not safety.diet_compatible:
        raise CommerceError(
            ErrorCode.DIET_VIOLATION,
            f"Dish '{dish.name}' violates group dietary safety ({combined_diet.value}).",
            http_status=400,
        )
    if safety.allergen_conflicts:
        conflicts = ", ".join(safety.allergen_conflicts)
        raise CommerceError(
            ErrorCode.ALLERGEN_CONFLICT,
            f"Dish '{dish.name}' conflicts with excluded allergens: {conflicts}.",
            http_status=400,
        )

    # Check host group budget atomically (participants can NEVER exceed/raise host budget!)
    if group.budget_paise is not None:
        other_rows = (
            await db.execute(
                select(GroupCartItem, Dish)
                .join(Dish, Dish.id == GroupCartItem.dish_id)
                .where(
                    GroupCartItem.group_id == group.id,
                    ~(
                        (GroupCartItem.participant_id == member.id)
                        & (GroupCartItem.dish_id == dish.id)
                    ),
                )
            )
        ).all()
        other_total = sum(g.quantity * d.price_paise for g, d in other_rows)
        projected = other_total + quantity * dish.price_paise
        if projected > group.budget_paise and member.role != GroupRole.HOST:
            cap = group.budget_paise / 100
            raise CommerceError(
                ErrorCode.BUDGET_EXCEEDED,
                f"Contribution would exceed the host's group budget (₹{cap:.0f}).",
                http_status=400,
            )

    if group.restaurant_id is None:
        group.restaurant_id = rest.id

    existing_item = (
        await db.execute(
            select(GroupCartItem).where(
                GroupCartItem.group_id == group.id,
                GroupCartItem.participant_id == member.id,
                GroupCartItem.dish_id == dish.id,
            )
        )
    ).scalar_one_or_none()
    if existing_item is not None:
        existing_item.quantity = quantity
    else:
        db.add(
            GroupCartItem(
                group_id=group.id,
                participant_id=member.id,
                dish_id=dish.id,
                quantity=quantity,
            )
        )

    await _bump_version(
        db,
        group,
        "item_updated",
        f"{member.display_name} set {dish.name} × {quantity}.",
    )
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=user_id)


async def remove_contribution(
    db: AsyncSession,
    *,
    group_id: UUID,
    actor_user_id: UUID,
    item_id: UUID,
) -> dict[str, Any]:
    group = await _lock_group(db, group_id)
    actor = await _load_active_member(db, group_id=group_id, user_id=actor_user_id)
    if group.status != GroupSessionStatus.OPEN and actor.role != GroupRole.HOST:
        raise CommerceError(ErrorCode.INVALID_STATE, "Group is locked.", http_status=409)

    item = await db.get(GroupCartItem, item_id)
    if item is None or item.group_id != group.id:
        raise CommerceError(ErrorCode.NOT_FOUND, "Contribution not found.", http_status=404)
    if item.participant_id != actor.id and actor.role != GroupRole.HOST:
        raise CommerceError(
            ErrorCode.FORBIDDEN,
            "Participants may remove only their own contributions.",
            http_status=403,
        )

    await db.delete(item)
    await db.flush()
    remaining = (
        await db.execute(
            select(GroupCartItem.id).where(GroupCartItem.group_id == group.id).limit(1)
        )
    ).first()
    if remaining is None:
        group.restaurant_id = None
    await _bump_version(db, group, "item_removed", f"{actor.display_name} removed a contribution.")
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=actor_user_id)


async def remove_participant(
    db: AsyncSession,
    *,
    group_id: UUID,
    host_user_id: UUID,
    participant_id: UUID,
) -> dict[str, Any]:
    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may remove members.", http_status=403
        )
    target = await db.get(GroupParticipant, participant_id)
    if target is None or target.group_id != group.id:
        raise CommerceError(ErrorCode.NOT_FOUND, "Participant not found.", http_status=404)
    if target.role == GroupRole.HOST:
        raise CommerceError(
            ErrorCode.INVALID_STATE, "Host cannot remove themselves.", http_status=400
        )

    target.removed_at = utc_now()
    await db.execute(
        delete(GroupCartItem).where(
            GroupCartItem.group_id == group.id,
            GroupCartItem.participant_id == target.id,
        )
    )
    remaining = (
        await db.execute(
            select(GroupCartItem.id).where(GroupCartItem.group_id == group.id).limit(1)
        )
    ).first()
    if remaining is None:
        group.restaurant_id = None
    await _bump_version(db, group, "participant_removed", f"{target.display_name} was removed.")
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=host_user_id)


async def update_group_status(
    db: AsyncSession,
    *,
    group_id: UUID,
    host_user_id: UUID,
    status: GroupSessionStatus,
) -> dict[str, Any]:
    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may change group status.", http_status=403
        )
    if group.status == GroupSessionStatus.CHECKED_OUT:
        raise CommerceError(
            ErrorCode.INVALID_STATE, "Group order is already checked out.", http_status=409
        )
    # TG-03: checked_out can ONLY be set transactionally by place_group_order!
    if status == GroupSessionStatus.CHECKED_OUT:
        raise CommerceError(
            ErrorCode.INVALID_STATE,
            "Group status 'checked_out' can only be set by completing group checkout.",
            http_status=400,
        )
    group.status = status
    await _bump_version(db, group, f"status_{status.value}", f"Group marked {status.value}.")
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=host_user_id)


async def update_group_budget(
    db: AsyncSession,
    *,
    group_id: UUID,
    host_user_id: UUID,
    budget_inr: int | None,
) -> dict[str, Any]:
    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may update the group budget.", http_status=403
        )
    group.budget_paise = budget_inr * 100 if budget_inr is not None else None
    await _bump_version(db, group, "budget_updated", "Host updated group budget.")
    await db.commit()
    return await _serialize_group(db, group=group, viewer_user_id=host_user_id)


async def preview_group_order(
    db: AsyncSession,
    *,
    group_id: UUID,
    host_user_id: UUID,
    settings: Settings,
    address_id: UUID | None = None,
    request_id: str = "group",
) -> dict[str, Any]:
    """Host-only: mint standalone group-scoped OrderConfirmation WITHOUT mutating host Cart."""
    host_profile = (
        await db.execute(
            select(UserProfile)
            .where(UserProfile.user_id == host_user_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if host_profile is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Host profile not found.", http_status=404)

    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may preview group checkout.", http_status=403
        )
    if group.status == GroupSessionStatus.CHECKED_OUT:
        raise CommerceError(
            ErrorCode.INVALID_STATE, "Group order has already been placed.", http_status=409
        )
    if group.status == GroupSessionStatus.CLOSED:
        raise CommerceError(ErrorCode.INVALID_STATE, "Group session is closed.", http_status=409)

    items = (
        await db.execute(
            select(GroupCartItem, GroupParticipant, Dish, DishSafetyMetadata)
            .join(GroupParticipant, GroupParticipant.id == GroupCartItem.participant_id)
            .join(Dish, Dish.id == GroupCartItem.dish_id)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(
                GroupCartItem.group_id == group.id,
                GroupParticipant.removed_at.is_(None),
            )
            .order_by(GroupCartItem.dish_id.asc(), GroupParticipant.id.asc())
        )
    ).all()
    if not items or group.restaurant_id is None:
        raise CommerceError(ErrorCode.CART_EMPTY, "Group cart is empty.", http_status=400)

    rest = (
        await db.execute(
            select(Restaurant)
            .where(Restaurant.id == group.restaurant_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if rest is None or not rest.is_open:
        raise CommerceError(
            ErrorCode.RESTAURANT_CLOSED, "Restaurant is now closed.", http_status=409
        )

    if address_id is not None:
        addr = (
            await db.execute(
                select(UserAddress)
                .where(UserAddress.id == address_id, UserAddress.user_id == host_user_id)
                .with_for_update(read=True)
            )
        ).scalar_one_or_none()
    else:
        addr = (
            await db.execute(
                select(UserAddress)
                .where(UserAddress.user_id == host_user_id)
                .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
                .limit(1)
                .with_for_update(read=True)
            )
        ).scalar_one_or_none()
    if addr is None:
        raise CommerceError(
            ErrorCode.INVALID_ADDRESS,
            "Host delivery address not found.",
            http_status=404,
            policy_rule="POL-OWNERSHIP",
        )
    assert_serviceable_city(
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        restaurant_city=rest.city,
        delivery_city=addr.city,
    )

    member_user_ids = sorted({part.user_id for _, part, _, _ in items})
    member_profiles = {
        p.user_id: p
        for p in (
            await db.execute(
                select(UserProfile)
                .where(UserProfile.user_id.in_(member_user_ids))
                .with_for_update(read=True)
            )
        )
        .scalars()
        .all()
    }

    agg_map: dict[str, dict[str, Any]] = {}
    price_qty_pairs: list[tuple[int, int]] = []
    prep_times: list[int] = []
    snap_items: list[tuple[UUID, str, int, int]] = []
    member_snaps: dict[UUID, tuple[UUID, str, list[str]]] = {}

    for g_item, part, dish, meta in items:
        mp = member_profiles.get(part.user_id)
        part_eff_diet = resolve_effective_diet(
            profile_diet=mp.diet if mp else part.diet,
            requested_diet=part.diet,
        )
        combined_diet = resolve_effective_diet(
            profile_diet=host_profile.diet,
            requested_diet=part_eff_diet,
        )
        combined_allergens = normalize_allergens(
            list(host_profile.allergens) + list(part.allergens) + (list(mp.allergens) if mp else [])
        )
        member_snaps[part.id] = (part.id, part_eff_diet.value, combined_allergens)
        ev = evaluate_dish_safety(
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=list(meta.inferred_potential_allergens) if meta else None,
            dish_advisory_notes=list(meta.advisory_notes) if meta else None,
            user_diet=combined_diet,
            user_allergens=combined_allergens,
            restaurant_is_open=rest.is_open,
        )
        if not ev.diet_compatible or ev.allergen_conflicts:
            raise CommerceError(
                ErrorCode.ALLERGEN_CONFLICT if ev.allergen_conflicts else ErrorCode.DIET_VIOLATION,
                f"Item '{dish.name}' from {part.display_name} fails safety revalidation.",
                http_status=400,
                policy_rule="POL-ALLERGEN" if ev.allergen_conflicts else "POL-DIET",
            )
        snap_items.append((part.id, dish.id, g_item.quantity, dish.price_paise))
        price_qty_pairs.append((dish.price_paise, g_item.quantity))
        prep_times.append(dish.prep_minutes)
        if dish.id in agg_map:
            agg_map[dish.id]["quantity"] += g_item.quantity
            if agg_map[dish.id]["quantity"] > 50:
                raise CommerceError(
                    ErrorCode.INVALID_QUANTITY,
                    f"Aggregated quantity for {dish.id} exceeds 50.",
                    http_status=400,
                )
        else:
            agg_map[dish.id] = {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type.value,
                "jain_friendly": dish.jain_friendly,
                "allergens": list(dish.allergens),
                "enforced_allergens": ev.effective_allergens,
                "quantity": g_item.quantity,
                "unit_price_paise": dish.price_paise,
                "prep_minutes": dish.prep_minutes,
                "advisory_notes": ev.advisory_notes,
            }

    total_paise = compute_canonical_subtotal_paise(price_qty_pairs)
    eta_res = estimate_eta(
        origin_lat=rest.lat,
        origin_lng=rest.lng,
        dest_lat=addr.lat,
        dest_lng=addr.lng,
        prep_times=prep_times,
        road_factor=settings.simulated_road_factor,
        speed_kmh=settings.simulated_travel_speed_kmh,
        min_travel_minutes=settings.simulated_min_travel_minutes,
    )
    budgets = [v for v in (host_profile.budget_paise, group.budget_paise) if v is not None]
    eff_budget_paise = min(budgets) if budgets else None
    requires_budget_override = eff_budget_paise is not None and total_paise > eff_budget_paise
    requires_big_order_ack = total_paise > settings.big_order_threshold_paise

    # Reference host cart WITHOUT mutating it (prevents personal cart clobbering, TG-03!)
    host_cart = (
        await db.execute(select(Cart).where(Cart.user_id == host_user_id))
    ).scalar_one_or_none()
    if host_cart is None:
        host_cart = Cart(user_id=host_user_id, version=1)
        db.add(host_cart)
        await db.flush()

    await _invalidate_group_confirmation(db, group, "superseded_by_new_group_preview")
    group.status = GroupSessionStatus.LOCKED
    group.version += 1

    group_snap_hash = _compute_group_snapshot_hash(
        group_id=group.id,
        group_version=group.version,
        restaurant_id=rest.id,
        address_id=addr.id,
        items=snap_items,
        members=list(member_snaps.values()),
        total_paise=total_paise,
    )
    items_snapshot = [
        {
            **entry,
            "unit_price_inr": round(entry["unit_price_paise"] / 100.0, 2),
            "line_total_paise": entry["unit_price_paise"] * entry["quantity"],
            "line_total_inr": round((entry["unit_price_paise"] * entry["quantity"]) / 100.0, 2),
        }
        for _, entry in sorted(agg_map.items())
    ]

    conf_token = generate_confirmation_token()
    now = utc_now()
    expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)
    conf = OrderConfirmation(
        confirmation_token=conf_token,
        user_id=host_user_id,
        cart_id=host_cart.id,
        cart_version=host_cart.version,
        restaurant_id=rest.id,
        address_id=addr.id,
        cart_hash=group_snap_hash,
        policy_hash=group_snap_hash,
        items_snapshot=items_snapshot,
        subtotal_paise=total_paise,
        total_paise=total_paise,
        eta_minutes=eta_res.eta_minutes,
        effective_budget_paise=eff_budget_paise,
        requires_budget_override=requires_budget_override,
        requires_big_order_ack=requires_big_order_ack,
        expires_at=expires_at,
        confirmation_scope="group",
        group_session_id=group.id,
        group_version=group.version,
        group_snapshot_hash=group_snap_hash,
    )
    db.add(conf)
    await db.flush()

    group.active_confirmation_id = conf.id
    _record_event(
        db,
        group=group,
        event_type="preview_created",
        message="Host locked group and generated checkout preview.",
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=host_user_id,
        action="group.order.preview",
        resource_type="order_confirmation",
        resource_id=str(conf.id),
        outcome="ALLOW",
        details={
            "group_id": str(group.id),
            "group_version": group.version,
            "total_paise": total_paise,
            "requires_budget_override": requires_budget_override,
            "requires_big_order_ack": requires_big_order_ack,
        },
    )
    await db.commit()

    reqs: list[str] = []
    if requires_budget_override:
        reqs.append("BUDGET_OVERRIDE_REQUIRED")
    if requires_big_order_ack:
        reqs.append("BIG_ORDER_ACK_REQUIRED")

    return {
        "confirmation_id": conf_token,
        "confirmation_scope": "group",
        "group_session_id": str(group.id),
        "group_version": group.version,
        "expires_at": expires_at.isoformat(),
        "ttl_seconds": settings.confirmation_ttl_seconds,
        "cart_version": host_cart.version,
        "cart_hash": group_snap_hash,
        "policy_hash": group_snap_hash,
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "is_open": rest.is_open,
            "open_hours": rest.open_hours,
            "city": rest.city,
        },
        "delivery_address": {
            "id": str(addr.id),
            "label": addr.label,
            "address_line": addr.address_line,
            "city": addr.city,
            "lat": addr.lat,
            "lng": addr.lng,
        },
        "items": items_snapshot,
        "subtotal_paise": total_paise,
        "total_paise": total_paise,
        "total_inr": round(total_paise / 100.0, 2),
        "eta_minutes": eta_res.eta_minutes,
        "effective_budget_paise": eff_budget_paise,
        "requires_budget_override": requires_budget_override,
        "budget_override_authorized": False,
        "requires_big_order_ack": requires_big_order_ack,
        "big_order_acked": False,
        "big_order_threshold_paise": settings.big_order_threshold_paise,
        "policy_checks": {
            "restaurant_open": True,
            "diet_ok": True,
            "allergen_ok": True,
            "budget_ok": not requires_budget_override,
        },
        "additional_requirements": reqs,
        "simulated_pricing_note": "Final total equals exact sum of authoritative dish prices.",
    }


async def place_group_order(
    db: AsyncSession,
    *,
    group_id: UUID,
    host_user_id: UUID,
    confirmation_id: str,
    big_order_ack_token: str | None,
    settings: Settings,
    request_id: str = "group",
) -> dict[str, Any]:
    """Atomic standalone group checkout: NEVER touches host personal cart (TG-03)."""
    host_profile = (
        await db.execute(
            select(UserProfile)
            .where(UserProfile.user_id == host_user_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if host_profile is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Host profile not found.", http_status=404)

    group = await _lock_group(db, group_id)
    if group.host_user_id != host_user_id:
        raise CommerceError(
            ErrorCode.FORBIDDEN, "Only the host may place the group order.", http_status=403
        )
    if group.status == GroupSessionStatus.CHECKED_OUT:
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Group order has already been placed.",
            http_status=409,
        )
    if group.status != GroupSessionStatus.LOCKED or group.active_confirmation_id is None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Group preview is missing or invalidated. Generate a fresh preview first.",
            http_status=409,
        )

    conf = (
        await db.execute(
            select(OrderConfirmation)
            .where(OrderConfirmation.id == group.active_confirmation_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    now = utc_now()
    if (
        conf is None
        or conf.user_id != host_user_id
        or not hmac.compare_digest(conf.confirmation_token, confirmation_id)
        or conf.confirmation_scope != "group"
        or conf.group_session_id != group.id
    ):
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Confirmation token does not match this group's active preview.",
            http_status=409,
        )
    if conf.consumed_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Group confirmation has already been consumed.",
            http_status=409,
        )
    if conf.invalidated_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Group preview was invalidated. Generate a fresh preview.",
            http_status=409,
        )
    if conf.expires_at <= now:
        raise CommerceError(
            ErrorCode.CONFIRMATION_EXPIRED,
            "Group confirmation expired. Generate a fresh preview.",
            http_status=409,
        )
    if conf.group_version != group.version:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Group cart changed after preview. Generate a fresh preview.",
            http_status=409,
        )

    items = (
        await db.execute(
            select(GroupCartItem, GroupParticipant, Dish, DishSafetyMetadata)
            .join(GroupParticipant, GroupParticipant.id == GroupCartItem.participant_id)
            .join(Dish, Dish.id == GroupCartItem.dish_id)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(
                GroupCartItem.group_id == group.id,
                GroupParticipant.removed_at.is_(None),
            )
            .order_by(GroupCartItem.dish_id.asc(), GroupParticipant.id.asc())
        )
    ).all()
    if not items or group.restaurant_id is None:
        raise CommerceError(ErrorCode.CART_EMPTY, "Group cart is empty.", http_status=400)

    rest = (
        await db.execute(
            select(Restaurant)
            .where(Restaurant.id == group.restaurant_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if rest is None or not rest.is_open:
        raise CommerceError(
            ErrorCode.RESTAURANT_CLOSED, "Restaurant is now closed.", http_status=409
        )

    addr = (
        await db.execute(
            select(UserAddress)
            .where(UserAddress.id == conf.address_id, UserAddress.user_id == host_user_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if addr is None:
        raise CommerceError(
            ErrorCode.INVALID_ADDRESS,
            "Delivery address was removed after preview.",
            http_status=409,
        )
    assert_serviceable_city(
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        restaurant_city=rest.city,
        delivery_city=addr.city,
    )

    member_user_ids = sorted({part.user_id for _, part, _, _ in items})
    member_profiles = {
        p.user_id: p
        for p in (
            await db.execute(
                select(UserProfile)
                .where(UserProfile.user_id.in_(member_user_ids))
                .with_for_update(read=True)
            )
        )
        .scalars()
        .all()
    }

    snap_items: list[tuple[UUID, str, int, int]] = []
    price_qty_pairs: list[tuple[int, int]] = []
    prep_times: list[int] = []
    member_snaps: dict[UUID, tuple[UUID, str, list[str]]] = {}
    agg_items: dict[str, dict[str, Any]] = {}

    for g_item, part, dish, meta in items:
        mp = member_profiles.get(part.user_id)
        part_eff_diet = resolve_effective_diet(
            profile_diet=mp.diet if mp else part.diet,
            requested_diet=part.diet,
        )
        combined_diet = resolve_effective_diet(
            profile_diet=host_profile.diet,
            requested_diet=part_eff_diet,
        )
        combined_allergens = normalize_allergens(
            list(host_profile.allergens) + list(part.allergens) + (list(mp.allergens) if mp else [])
        )
        member_snaps[part.id] = (part.id, part_eff_diet.value, combined_allergens)
        ev = evaluate_dish_safety(
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=list(meta.inferred_potential_allergens) if meta else None,
            dish_advisory_notes=list(meta.advisory_notes) if meta else None,
            user_diet=combined_diet,
            user_allergens=combined_allergens,
            restaurant_is_open=rest.is_open,
        )
        if not ev.diet_compatible or ev.allergen_conflicts:
            raise CommerceError(
                ErrorCode.ALLERGEN_CONFLICT if ev.allergen_conflicts else ErrorCode.DIET_VIOLATION,
                f"Item '{dish.name}' from {part.display_name} fails checkout safety check.",
                http_status=409,
            )
        snap_items.append((part.id, dish.id, g_item.quantity, dish.price_paise))
        price_qty_pairs.append((dish.price_paise, g_item.quantity))
        prep_times.append(dish.prep_minutes)
        if dish.id in agg_items:
            agg_items[dish.id]["quantity"] += g_item.quantity
        else:
            agg_items[dish.id] = {
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": g_item.quantity,
                "unit_price_paise": dish.price_paise,
            }

    total_paise = compute_canonical_subtotal_paise(price_qty_pairs)
    if total_paise != conf.total_paise:
        raise CommerceError(
            ErrorCode.PRICE_CHANGED,
            "Dish prices changed after preview. Generate a fresh preview.",
            http_status=409,
        )
    live_hash = _compute_group_snapshot_hash(
        group_id=group.id,
        group_version=group.version,
        restaurant_id=rest.id,
        address_id=addr.id,
        items=snap_items,
        members=list(member_snaps.values()),
        total_paise=total_paise,
    )
    if conf.group_snapshot_hash != live_hash:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Group snapshot or member safety profile changed after preview.",
            http_status=409,
        )

    budgets = [v for v in (host_profile.budget_paise, group.budget_paise) if v is not None]
    eff_budget_paise = min(budgets) if budgets else None
    budget_override_used = False
    if eff_budget_paise is not None and total_paise > eff_budget_paise:
        if (
            conf.budget_override_authorized_at is None
            or conf.budget_override_amount_paise is None
            or conf.budget_override_amount_paise < total_paise
        ):
            raise CommerceError(
                ErrorCode.BUDGET_OVERRIDE_REQUIRED,
                "Explicit budget override authorization is required before placing this order.",
                http_status=409,
                policy_rule="POL-BUDGET",
            )
        budget_override_used = True

    big_order_ack = False
    if total_paise > settings.big_order_threshold_paise:
        if (
            conf.big_order_acked_at is None
            or not conf.big_order_ack_token_hash
            or not big_order_ack_token
            or not hmac.compare_digest(
                conf.big_order_ack_token_hash, hash_token(big_order_ack_token)
            )
        ):
            raise CommerceError(
                ErrorCode.BIG_ORDER_ACK_REQUIRED,
                "Explicit high-value acknowledgement (>₹2,000) is required.",
                http_status=409,
                policy_rule="POL-BIG-ORDER",
            )
        big_order_ack = True

    eta_res = estimate_eta(
        origin_lat=rest.lat,
        origin_lng=rest.lng,
        dest_lat=addr.lat,
        dest_lng=addr.lng,
        prep_times=prep_times,
        road_factor=settings.simulated_road_factor,
        speed_kmh=settings.simulated_travel_speed_kmh,
        min_travel_minutes=settings.simulated_min_travel_minutes,
    )

    order = Order(
        order_number=order_service._generate_order_number(),
        user_id=host_user_id,
        restaurant_id=rest.id,
        address_id=addr.id,
        delivery_address_snapshot={
            "id": str(addr.id),
            "label": addr.label,
            "address_line": addr.address_line,
            "city": addr.city,
            "lat": addr.lat,
            "lng": addr.lng,
        },
        confirmation_id=conf.id,
        status=OrderStatus.PLACED,
        subtotal_paise=total_paise,
        total_paise=total_paise,
        eta_minutes=eta_res.eta_minutes,
        big_order_ack=big_order_ack,
        budget_override_used=budget_override_used,
        placed_at=now,
    )
    db.add(order)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Group confirmation has already been used.",
            http_status=409,
        ) from exc

    for _, entry in sorted(agg_items.items()):
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=entry["dish_id"],
                dish_name_snapshot=entry["name"],
                quantity=entry["quantity"],
                unit_price_paise=entry["unit_price_paise"],
                line_total_paise=entry["unit_price_paise"] * entry["quantity"],
            )
        )
    db.add(
        OrderEvent(
            order_id=order.id,
            status=OrderStatus.PLACED,
            message=f"Group order placed ({group.title}).",
            actor="user",
            created_at=now,
        )
    )
    conf.consumed_at = now
    group.status = GroupSessionStatus.CHECKED_OUT
    group.last_order_id = order.id
    group.active_confirmation_id = None
    group.invite_revoked_at = now
    group.version += 1
    _record_event(
        db,
        group=group,
        event_type="checked_out",
        message=f"Host placed group order {order.order_number}.",
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=host_user_id,
        action="group.order.placed",
        resource_type="order",
        resource_id=str(order.id),
        outcome="ALLOW",
        details={
            "group_id": str(group.id),
            "order_number": order.order_number,
            "total_paise": total_paise,
        },
    )
    await db.commit()
    res = await order_service._load_order_response(db, order)
    return res.model_dump(mode="json")
