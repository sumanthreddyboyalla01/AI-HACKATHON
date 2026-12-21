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
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import CommerceError, ErrorCode
from app.core.policies import DietType, normalize_allergens
from app.db.base import utc_now
from app.models.entities import (
    Cart,
    CartItem,
    Dish,
    DishSafetyMetadata,
    GroupCartItem,
    GroupEvent,
    GroupParticipant,
    GroupRole,
    GroupSession,
    GroupSessionStatus,
    OrderConfirmation,
    Restaurant,
    UserProfile,
)
from app.services import order_service
from app.services.policy_engine import evaluate_dish_safety, resolve_effective_diet


def _hash_invite_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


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
    clean_name = display_name.strip()[:80] or "Guest"
    clean_allergens = normalize_allergens(allergens)

    if existing is not None:
        if existing.removed_at is not None:
            raise CommerceError(
                ErrorCode.FORBIDDEN,
                "You were removed from this group session by the host.",
                http_status=403,
            )
        existing.display_name = clean_name
        existing.diet = diet
        existing.allergens = clean_allergens
    else:
        db.add(
            GroupParticipant(
                group_id=group.id,
                user_id=user_id,
                display_name=clean_name,
                role=GroupRole.PARTICIPANT,
                diet=diet,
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
    if group.restaurant_id is not None and group.restaurant_id != rest.id:
        raise CommerceError(
            ErrorCode.CART_RESTAURANT_CONFLICT,
            "All group contributions must come from the same restaurant.",
            http_status=409,
        )

    # Enforce BOTH participant's declared diet/allergens AND host's mandatory safety rules!
    combined_diet = resolve_effective_diet(
        profile_diet=host_profile.diet,
        requested_diet=member.diet,
    )
    combined_allergens = normalize_allergens(list(host_profile.allergens) + list(member.allergens))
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
) -> dict[str, Any]:
    """Host-only: lock group, sync validated items into host cart, and mint real preview."""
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
        )
    ).all()
    if not items or group.restaurant_id is None:
        raise CommerceError(ErrorCode.CART_EMPTY, "Group cart is empty.", http_status=400)

    rest = await db.get(Restaurant, group.restaurant_id)
    if rest is None or not rest.is_open:
        raise CommerceError(
            ErrorCode.RESTAURANT_CLOSED, "Restaurant is now closed.", http_status=409
        )

    host_profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == host_user_id))
    ).scalar_one()

    # Revalidate EVERY contribution against host + participant safety policies
    agg_qty: dict[str, int] = {}
    for g_item, part, dish, meta in items:
        combined_diet = resolve_effective_diet(
            profile_diet=host_profile.diet, requested_diet=part.diet
        )
        combined_allergens = normalize_allergens(
            list(host_profile.allergens) + list(part.allergens)
        )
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
            )
        agg_qty[dish.id] = agg_qty.get(dish.id, 0) + g_item.quantity

    # Sync strictly into host's own Cart inside this transaction
    host_cart = (
        await db.execute(select(Cart).where(Cart.user_id == host_user_id).with_for_update())
    ).scalar_one()
    await db.execute(delete(CartItem).where(CartItem.cart_id == host_cart.id))
    host_cart.restaurant_id = group.restaurant_id
    host_cart.version += 1
    for did, qty in agg_qty.items():
        if qty > 50:
            raise CommerceError(
                ErrorCode.INVALID_QUANTITY,
                f"Aggregated quantity for {did} exceeds 50.",
                http_status=400,
            )
        db.add(CartItem(cart_id=host_cart.id, dish_id=did, quantity=qty))
    await db.flush()

    per_order_inr = (group.budget_paise // 100) if group.budget_paise is not None else None
    preview = await order_service.preview_order(
        db,
        user_id=host_user_id,
        settings=settings,
        address_id=address_id,
        per_order_budget_inr=per_order_inr,
    )
    conf = (
        await db.execute(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == preview.confirmation_id
            )
        )
    ).scalar_one()
    group.status = GroupSessionStatus.LOCKED
    group.active_confirmation_id = conf.id
    group.version += 1
    _record_event(
        db,
        group=group,
        event_type="preview_created",
        message="Host locked group and generated checkout preview.",
    )
    await db.commit()
    return preview.model_dump(mode="json")


async def place_group_order(
    db: AsyncSession,
    *,
    group_id: UUID,
    host_user_id: UUID,
    confirmation_id: str,
    big_order_ack_token: str | None,
    settings: Settings,
) -> dict[str, Any]:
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
    bound_conf = await db.get(OrderConfirmation, group.active_confirmation_id)
    if (
        bound_conf is None
        or bound_conf.confirmation_token != confirmation_id
        or bound_conf.invalidated_at is not None
    ):
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Confirmation token does not match this group's active preview.",
            http_status=409,
        )
    order = await order_service.place_order(
        db,
        user_id=host_user_id,
        confirmation_id=confirmation_id,
        big_order_ack_token=big_order_ack_token,
        settings=settings,
    )
    # Mark session checked out atomically
    group = await _lock_group(db, group_id)
    group.status = GroupSessionStatus.CHECKED_OUT
    group.last_order_id = order.order_id
    group.active_confirmation_id = None
    group.invite_revoked_at = utc_now()
    group.version += 1
    _record_event(
        db,
        group=group,
        event_type="checked_out",
        message=f"Host placed group order {order.order_number}.",
    )
    await db.commit()
    return order.model_dump(mode="json")
