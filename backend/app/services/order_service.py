"""Pure order preview, server-validated authorizations, atomic checkout & lifecycle service.

Canonical consistent lock order (prevents deadlocks under concurrent traffic):
  1. user_profiles (FOR SHARE)
  2. carts (FOR UPDATE)
  3. order_confirmations (FOR UPDATE)
  4. restaurants (FOR SHARE)
  5. dishes (FOR SHARE, ascending by dish_id)
  6. user_addresses (FOR SHARE)
  7. orders (FOR UPDATE)
"""

import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import CommerceError, ErrorCode
from app.core.security import generate_confirmation_token, hash_token
from app.db.base import utc_now
from app.models.entities import (
    Cart,
    CartItem,
    Dish,
    DishSafetyMetadata,
    Order,
    OrderConfirmation,
    OrderEvent,
    OrderItem,
    OrderStatus,
    Restaurant,
    UserAddress,
    UserProfile,
)
from app.schemas.commerce import (
    AcknowledgeHighValueResponse,
    AuthorizeBudgetOverrideResponse,
    CartItemView,
    CartRestaurantView,
    OrderEventView,
    OrderItemView,
    OrderResponse,
    PreviewAddressView,
    PreviewOrderResponse,
    PreviewPolicyChecks,
)
from app.services.audit import record_audit_event
from app.services.catalog_locks import lock_dishes, locked_restaurant
from app.services.eta import estimate_eta
from app.services.policy_engine import (
    assert_dish_orderable,
    assert_restaurant_open,
    assert_serviceable_city,
    compute_canonical_subtotal_paise,
    compute_cart_hash,
    compute_policy_hash,
    evaluate_dish_safety,
    resolve_effective_cart_constraints,
)

# Strict legal state-machine transitions
ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PLACED: {OrderStatus.ACCEPTED, OrderStatus.CANCELLED},
    OrderStatus.ACCEPTED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.OUT_FOR_DELIVERY, OrderStatus.CANCELLED},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}

NEXT_SIMULATED_STATUS: dict[OrderStatus, tuple[OrderStatus, str]] = {
    OrderStatus.PLACED: (OrderStatus.ACCEPTED, "Restaurant accepted your order (simulated)."),
    OrderStatus.ACCEPTED: (
        OrderStatus.PREPARING,
        "Kitchen started preparing your food (simulated).",
    ),
    OrderStatus.PREPARING: (
        OrderStatus.OUT_FOR_DELIVERY,
        "Delivery partner picked up your order (simulated).",
    ),
    OrderStatus.OUT_FOR_DELIVERY: (OrderStatus.DELIVERED, "Order delivered (simulated)."),
}

CANCELLABLE_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.PLACED, OrderStatus.ACCEPTED, OrderStatus.PREPARING}
)


def _generate_order_number() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    suffix = secrets.token_hex(3).upper()
    return f"TWG-{stamp}-{suffix}"


async def _load_order_response(db: AsyncSession, order: Order) -> OrderResponse:
    restaurant = await db.get(Restaurant, order.restaurant_id)
    items = (
        (
            await db.execute(
                select(OrderItem)
                .where(OrderItem.order_id == order.id)
                .order_by(OrderItem.dish_id.asc())
            )
        )
        .scalars()
        .all()
    )
    events = (
        (
            await db.execute(
                select(OrderEvent)
                .where(OrderEvent.order_id == order.id)
                .order_by(OrderEvent.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return OrderResponse(
        order_id=order.id,
        order_number=order.order_number,
        status=order.status,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name if restaurant else order.restaurant_id,
        subtotal_paise=order.subtotal_paise,
        total_paise=order.total_paise,
        total_inr=round(order.total_paise / 100.0, 2),
        eta_minutes=order.eta_minutes,
        big_order_ack=order.big_order_ack,
        budget_override_used=order.budget_override_used,
        delivery_address=order.delivery_address_snapshot,
        items=[
            OrderItemView(
                dish_id=i.dish_id,
                name=i.dish_name_snapshot,
                quantity=i.quantity,
                unit_price_paise=i.unit_price_paise,
                unit_price_inr=round(i.unit_price_paise / 100.0, 2),
                line_total_paise=i.line_total_paise,
                line_total_inr=round(i.line_total_paise / 100.0, 2),
            )
            for i in items
        ],
        cancellable=order.status in CANCELLABLE_STATUSES,
        cancel_reason=order.cancel_reason,
        placed_at=order.placed_at,
        accepted_at=order.accepted_at,
        preparing_at=order.preparing_at,
        out_for_delivery_at=order.out_for_delivery_at,
        delivered_at=order.delivered_at,
        cancelled_at=order.cancelled_at,
        tracking_sse_url=f"/api/orders/{order.id}/events",
        events=[
            OrderEventView(
                id=e.id,
                status=e.status,
                message=e.message,
                actor=e.actor,
                created_at=e.created_at,
            )
            for e in events
        ],
    )


async def preview_order(
    db: AsyncSession,
    *,
    user_id: UUID,
    settings: Settings,
    address_id: UUID | None = None,
    per_order_budget_inr: int | None = None,
    request_id: str = "internal",
) -> PreviewOrderResponse:
    """Validate every policy and mint a bound single-use confirmation ID (never places order)."""
    # Lock order: 1. user_profiles, 2. carts, 4. restaurants, 5. dishes, 6. user_addresses
    profile = (
        await db.execute(
            select(UserProfile).where(UserProfile.user_id == user_id).with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "User profile not found.", http_status=404)

    cart = (
        await db.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if cart is None or cart.restaurant_id is None:
        raise CommerceError(
            ErrorCode.CART_EMPTY,
            "Your cart is empty. Add items before previewing.",
            http_status=400,
        )

    cart_items = (
        (
            await db.execute(
                select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.dish_id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not cart_items:
        raise CommerceError(
            ErrorCode.CART_EMPTY,
            "Your cart is empty. Add items before previewing.",
            http_status=400,
        )

    restaurant = await locked_restaurant(db, cart.restaurant_id)
    if restaurant is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Restaurant not found.", http_status=404)
    assert_restaurant_open(
        restaurant_id=restaurant.id, restaurant_name=restaurant.name, is_open=restaurant.is_open
    )

    dish_ids = [ci.dish_id for ci in cart_items]
    await lock_dishes(db, dish_ids)
    d_rows = (
        await db.execute(
            select(Dish, DishSafetyMetadata)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.id.in_(dish_ids))
            .order_by(Dish.id.asc())
            .execution_options(populate_existing=True)
        )
    ).all()
    dish_map = {d.id: (d, m) for d, m in d_rows}

    if address_id is not None:
        addr = (
            await db.execute(
                select(UserAddress)
                .where(UserAddress.id == address_id, UserAddress.user_id == user_id)
                .with_for_update(read=True)
            )
        ).scalar_one_or_none()
    else:
        addr = (
            await db.execute(
                select(UserAddress)
                .where(UserAddress.user_id == user_id)
                .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
                .limit(1)
                .with_for_update(read=True)
            )
        ).scalar_one_or_none()
    if addr is None:
        raise CommerceError(
            ErrorCode.INVALID_ADDRESS,
            "Delivery address not found or does not belong to your account.",
            http_status=404,
            policy_rule="POL-OWNERSHIP",
        )
    assert_serviceable_city(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        restaurant_city=restaurant.city,
        delivery_city=addr.city,
    )

    eff_diet, eff_allergens, effective_budget_paise, max_eta_limit = (
        resolve_effective_cart_constraints(
            profile_diet=profile.diet,
            profile_allergens=list(profile.allergens),
            profile_budget_paise=profile.budget_paise,
            cart_policy=cart.effective_policy_json,
            per_order_limit_paise=(
                per_order_budget_inr * 100 if per_order_budget_inr is not None else None
            ),
        )
    )

    items_snapshot: list[dict] = []
    item_views: list[CartItemView] = []
    price_qty_pairs: list[tuple[int, int]] = []
    prep_times: list[int] = []

    for ci in cart_items:
        entry = dish_map.get(ci.dish_id)
        if entry is None:
            raise CommerceError(
                ErrorCode.NOT_FOUND, f"Dish '{ci.dish_id}' missing.", http_status=404
            )
        dish, meta = entry
        if dish.restaurant_id != restaurant.id:
            raise CommerceError(
                ErrorCode.CART_RESTAURANT_CONFLICT,
                "Cart contains dishes from multiple restaurants.",
                http_status=409,
            )
        assert_dish_orderable(
            dish_id=dish.id,
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=list(meta.inferred_potential_allergens) if meta else None,
            user_diet=eff_diet,
            user_allergens=eff_allergens,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            restaurant_is_open=restaurant.is_open,
        )
        ev = evaluate_dish_safety(
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=list(meta.inferred_potential_allergens) if meta else None,
            dish_advisory_notes=list(meta.advisory_notes) if meta else None,
            user_diet=eff_diet,
            user_allergens=eff_allergens,
            restaurant_is_open=restaurant.is_open,
        )
        line_paise = dish.price_paise * ci.quantity
        price_qty_pairs.append((dish.price_paise, ci.quantity))
        prep_times.append(dish.prep_minutes)
        items_snapshot.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": ci.quantity,
                "unit_price_paise": dish.price_paise,
                "line_total_paise": line_paise,
            }
        )
        item_views.append(
            CartItemView(
                dish_id=dish.id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                allergens=sorted({a.lower() for a in dish.allergens}),
                enforced_allergens=ev.effective_allergens,
                quantity=ci.quantity,
                unit_price_paise=dish.price_paise,
                unit_price_inr=round(dish.price_paise / 100.0, 2),
                line_total_paise=line_paise,
                line_total_inr=round(line_paise / 100.0, 2),
                prep_minutes=dish.prep_minutes,
                advisory_notes=ev.advisory_notes,
            )
        )

    subtotal_paise = compute_canonical_subtotal_paise(price_qty_pairs)
    requires_budget_override = (
        effective_budget_paise is not None and subtotal_paise > effective_budget_paise
    )
    requires_big_order_ack = subtotal_paise > settings.big_order_threshold_paise

    eta = estimate_eta(
        origin_lat=restaurant.lat,
        origin_lng=restaurant.lng,
        dest_lat=addr.lat,
        dest_lng=addr.lng,
        prep_times=prep_times,
        road_factor=settings.simulated_road_factor,
        speed_kmh=settings.simulated_travel_speed_kmh,
        min_travel_minutes=settings.simulated_min_travel_minutes,
    )
    if max_eta_limit is not None and eta.eta_minutes > max_eta_limit:
        raise CommerceError(
            ErrorCode.ETA_EXCEEDED,
            f"Estimated delivery time ({eta.eta_minutes} min) exceeds your requested limit "
            f"({max_eta_limit} min).",
            http_status=400,
            policy_rule="POL-ETA",
            details={"eta_minutes": eta.eta_minutes, "max_eta_minutes": max_eta_limit},
        )

    cart_hash = compute_cart_hash(
        user_id=user_id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        address_id=addr.id,
        items_snapshot=items_snapshot,
        subtotal_paise=subtotal_paise,
        total_paise=subtotal_paise,
    )
    policy_hash = compute_policy_hash(
        user_diet=eff_diet,
        user_allergens=eff_allergens,
        effective_budget_paise=effective_budget_paise,
        address_city=addr.city,
        address_lat=addr.lat,
        address_lng=addr.lng,
        max_eta_minutes=max_eta_limit,
        policy_version=cart.policy_version,
    )

    now = utc_now()
    expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)
    conf_token = generate_confirmation_token()

    # Supersede older unused confirmations for this cart so only the latest preview is active
    await db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=now, invalidation_reason="SUPERSEDED_BY_NEW_PREVIEW")
    )

    conf = OrderConfirmation(
        confirmation_token=conf_token,
        user_id=user_id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        address_id=addr.id,
        cart_hash=cart_hash,
        policy_hash=policy_hash,
        items_snapshot=items_snapshot,
        subtotal_paise=subtotal_paise,
        total_paise=subtotal_paise,
        eta_minutes=eta.eta_minutes,
        effective_budget_paise=effective_budget_paise,
        requires_budget_override=requires_budget_override,
        requires_big_order_ack=requires_big_order_ack,
        expires_at=expires_at,
    )
    db.add(conf)
    await db.flush()

    additional_requirements: list[str] = []
    if requires_budget_override:
        additional_requirements.append(
            "EXPLICIT_BUDGET_OVERRIDE_REQUIRED: Order exceeds active budget; "
            "authorize specifically via /api/orders/authorize-budget-override."
        )
    if requires_big_order_ack:
        additional_requirements.append(
            "HIGH_VALUE_ACK_REQUIRED: Order exceeds ₹2,000; "
            "complete separate acknowledgement via /api/orders/acknowledge-high-value."
        )

    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="order.preview",
        resource_type="order_confirmation",
        resource_id=str(conf.id),
        outcome="ALLOW",
        details={
            "total_paise": subtotal_paise,
            "cart_version": cart.version,
            "requires_budget_override": requires_budget_override,
            "requires_big_order_ack": requires_big_order_ack,
        },
    )
    await db.commit()

    return PreviewOrderResponse(
        confirmation_id=conf_token,
        expires_at=expires_at,
        ttl_seconds=settings.confirmation_ttl_seconds,
        cart_version=cart.version,
        cart_hash=cart_hash,
        policy_hash=policy_hash,
        restaurant=CartRestaurantView(
            id=restaurant.id,
            name=restaurant.name,
            is_open=restaurant.is_open,
            open_hours=restaurant.open_hours,
            city=restaurant.city,
        ),
        delivery_address=PreviewAddressView(
            id=addr.id,
            label=addr.label,
            address_line=addr.address_line,
            city=addr.city,
            lat=addr.lat,
            lng=addr.lng,
        ),
        items=item_views,
        subtotal_paise=subtotal_paise,
        total_paise=subtotal_paise,
        total_inr=round(subtotal_paise / 100.0, 2),
        eta_minutes=eta.eta_minutes,
        effective_budget_paise=effective_budget_paise,
        requires_budget_override=requires_budget_override,
        budget_override_authorized=False,
        requires_big_order_ack=requires_big_order_ack,
        big_order_acked=False,
        big_order_threshold_paise=settings.big_order_threshold_paise,
        policy_checks=PreviewPolicyChecks(
            restaurant_open=True,
            diet_ok=True,
            allergen_ok=True,
            budget_ok=not requires_budget_override,
        ),
        additional_requirements=additional_requirements,
    )


async def authorize_budget_override(
    db: AsyncSession,
    *,
    user_id: UUID,
    confirmation_id: str,
    max_authorized_paise: int,
    request_id: str = "internal",
) -> AuthorizeBudgetOverrideResponse:
    """Record explicit one-time budget override authorization WITHOUT changing profile budget."""
    conf = (
        await db.execute(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.confirmation_token == confirmation_id,
                OrderConfirmation.user_id == user_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if conf is None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Confirmation ID not found.",
            http_status=404,
            policy_rule="POL-OWNERSHIP",
        )
    now = utc_now()
    if conf.consumed_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Confirmation ID has already been used.",
            http_status=409,
        )
    if conf.invalidated_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Confirmation ID is no longer valid. Please generate a new preview.",
            http_status=409,
        )
    if conf.expires_at <= now:
        raise CommerceError(
            ErrorCode.CONFIRMATION_EXPIRED,
            "Confirmation ID has expired. Please generate a new preview.",
            http_status=409,
        )
    if max_authorized_paise < conf.total_paise:
        raise CommerceError(
            ErrorCode.BUDGET_EXCEEDED,
            f"Authorized amount ({max_authorized_paise} paise) is less than the order total "
            f"({conf.total_paise} paise).",
            http_status=409,
            policy_rule="POL-BUDGET",
            details={
                "order_total_paise": conf.total_paise,
                "max_authorized_paise": max_authorized_paise,
            },
        )

    conf.budget_override_authorized_at = now
    conf.budget_override_amount_paise = max_authorized_paise
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="order.budget_override_authorized",
        resource_type="order_confirmation",
        resource_id=str(conf.id),
        outcome="ALLOW",
        details={
            "order_total_paise": conf.total_paise,
            "authorized_amount_paise": max_authorized_paise,
            "profile_budget_unchanged": True,
        },
    )
    await db.commit()
    return AuthorizeBudgetOverrideResponse(
        confirmation_id=confirmation_id,
        budget_override_authorized_at=now,
        authorized_amount_paise=max_authorized_paise,
    )


async def acknowledge_high_value(
    db: AsyncSession,
    *,
    user_id: UUID,
    confirmation_id: str,
    request_id: str = "internal",
) -> AcknowledgeHighValueResponse:
    """Server-validated secondary acknowledgement for orders strictly above ₹2,000."""
    conf = (
        await db.execute(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.confirmation_token == confirmation_id,
                OrderConfirmation.user_id == user_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if conf is None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Confirmation ID not found.",
            http_status=404,
            policy_rule="POL-OWNERSHIP",
        )
    now = utc_now()
    if conf.consumed_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Confirmation ID has already been used.",
            http_status=409,
        )
    if conf.invalidated_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Confirmation ID is no longer valid. Please generate a new preview.",
            http_status=409,
        )
    if conf.expires_at <= now:
        raise CommerceError(
            ErrorCode.CONFIRMATION_EXPIRED,
            "Confirmation ID has expired. Please generate a new preview.",
            http_status=409,
        )

    ack_token = f"hva_{secrets.token_urlsafe(32)}"
    conf.big_order_acked_at = now
    conf.big_order_ack_token_hash = hash_token(ack_token)

    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="order.high_value_acknowledged",
        resource_type="order_confirmation",
        resource_id=str(conf.id),
        outcome="ALLOW",
        details={"total_paise": conf.total_paise},
    )
    await db.commit()
    return AcknowledgeHighValueResponse(
        confirmation_id=confirmation_id,
        big_order_acked_at=now,
        big_order_ack_token=ack_token,
        total_paise=conf.total_paise,
    )


async def place_order(
    db: AsyncSession,
    *,
    user_id: UUID,
    confirmation_id: str,
    big_order_ack_token: str | None,
    settings: Settings,
    request_id: str = "internal",
) -> OrderResponse:
    """Atomically revalidate ALL policies, consume confirmation once, create order & clear cart."""
    now = utc_now()

    # Consistent canonical lock order:
    # 1. user_profiles -> 2. carts -> 3. order_confirmations -> 4. restaurants
    # -> 5. dishes (sorted asc) -> 6. user_addresses
    profile = (
        await db.execute(
            select(UserProfile).where(UserProfile.user_id == user_id).with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "User profile not found.", http_status=404)

    cart = (
        await db.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if cart is None:
        raise CommerceError(ErrorCode.CART_EMPTY, "Cart not found or empty.", http_status=400)

    # Lock confirmation row scoped strictly to owner
    conf = (
        await db.execute(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.confirmation_token == confirmation_id,
                OrderConfirmation.user_id == user_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if conf is None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Invalid confirmation ID.",
            http_status=404,
            policy_rule="POL-CONFIRMATION",
        )
    if conf.confirmation_scope != "personal":
        raise CommerceError(
            ErrorCode.CONFIRMATION_INVALID,
            "Group confirmation tokens cannot be redeemed on personal checkout.",
            http_status=403,
            policy_rule="POL-CONFIRMATION-SCOPE",
        )
    if conf.consumed_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Confirmation ID has already been consumed.",
            http_status=409,
            policy_rule="POL-REPLAY",
        )
    if conf.invalidated_at is not None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            f"Confirmation ID was invalidated ({conf.invalidation_reason or 'SUPERSEDED'}).",
            http_status=409,
            policy_rule="POL-CONFIRMATION",
        )
    if conf.expires_at <= now:
        raise CommerceError(
            ErrorCode.CONFIRMATION_EXPIRED,
            "Confirmation ID has expired. Please preview your order again.",
            http_status=409,
            policy_rule="POL-CONFIRMATION",
        )
    if conf.cart_id != cart.id or conf.cart_version != cart.version:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Cart changed after preview. Please preview your order again.",
            http_status=409,
            policy_rule="POL-CONFIRMATION",
        )

    restaurant = await locked_restaurant(db, conf.restaurant_id)
    if restaurant is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Restaurant not found.", http_status=404)
    assert_restaurant_open(
        restaurant_id=restaurant.id, restaurant_name=restaurant.name, is_open=restaurant.is_open
    )

    cart_items = (
        (
            await db.execute(
                select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.dish_id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not cart_items or cart.restaurant_id != conf.restaurant_id:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Cart contents no longer match confirmation.",
            http_status=409,
            policy_rule="POL-CONFIRMATION",
        )

    dish_ids = [ci.dish_id for ci in cart_items]
    await lock_dishes(db, dish_ids)
    d_rows = (
        await db.execute(
            select(Dish, DishSafetyMetadata)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.id.in_(dish_ids))
            .order_by(Dish.id.asc())
            .execution_options(populate_existing=True)
        )
    ).all()
    dish_map = {d.id: (d, m) for d, m in d_rows}

    addr = (
        await db.execute(
            select(UserAddress)
            .where(UserAddress.id == conf.address_id, UserAddress.user_id == user_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if addr is None:
        raise CommerceError(
            ErrorCode.INVALID_ADDRESS,
            "Delivery address is no longer available.",
            http_status=409,
            policy_rule="POL-OWNERSHIP",
        )
    assert_serviceable_city(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        restaurant_city=restaurant.city,
        delivery_city=addr.city,
    )

    eff_diet, eff_allergens, current_effective_budget, max_eta_limit = (
        resolve_effective_cart_constraints(
            profile_diet=profile.diet,
            profile_allergens=list(profile.allergens),
            profile_budget_paise=profile.budget_paise,
            cart_policy=cart.effective_policy_json,
            per_order_limit_paise=conf.effective_budget_paise,
        )
    )

    # Revalidate every item against CURRENT diet, allergens (incl. supplementary), and price!
    live_snapshot: list[dict] = []
    pairs: list[tuple[int, int]] = []
    prep_times: list[int] = []
    for ci in cart_items:
        entry = dish_map.get(ci.dish_id)
        if entry is None:
            raise CommerceError(
                ErrorCode.NOT_FOUND, f"Dish '{ci.dish_id}' missing.", http_status=404
            )
        dish, meta = entry
        assert_dish_orderable(
            dish_id=dish.id,
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=list(meta.inferred_potential_allergens) if meta else None,
            user_diet=eff_diet,
            user_allergens=eff_allergens,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            restaurant_is_open=restaurant.is_open,
        )
        line_paise = dish.price_paise * ci.quantity
        pairs.append((dish.price_paise, ci.quantity))
        prep_times.append(dish.prep_minutes)
        live_snapshot.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "quantity": ci.quantity,
                "unit_price_paise": dish.price_paise,
                "line_total_paise": line_paise,
            }
        )

    live_total_paise = compute_canonical_subtotal_paise(pairs)
    if live_total_paise != conf.total_paise:
        raise CommerceError(
            ErrorCode.PRICE_CHANGED,
            "Authoritative dish prices changed after preview. Please preview again.",
            http_status=409,
            policy_rule="POL-PRICE",
            details={"preview_total_paise": conf.total_paise, "live_total_paise": live_total_paise},
        )

    live_cart_hash = compute_cart_hash(
        user_id=user_id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        address_id=addr.id,
        items_snapshot=live_snapshot,
        subtotal_paise=live_total_paise,
        total_paise=live_total_paise,
    )
    if not hmac.compare_digest(live_cart_hash, conf.cart_hash):
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Cart snapshot hash mismatch. Please preview again.",
            http_status=409,
            policy_rule="POL-CONFIRMATION",
        )

    # Revalidate policy hash (profile + persisted request policy, budget, ETA & address)
    live_policy_hash = compute_policy_hash(
        user_diet=eff_diet,
        user_allergens=eff_allergens,
        effective_budget_paise=current_effective_budget,
        address_city=addr.city,
        address_lat=addr.lat,
        address_lng=addr.lng,
        max_eta_minutes=max_eta_limit,
        policy_version=cart.policy_version,
    )
    if conf.policy_hash and not hmac.compare_digest(live_policy_hash, conf.policy_hash):
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            "Your profile, budget, or delivery address changed after preview. "
            "Please preview again.",
            http_status=409,
            policy_rule="POL-CONFIRMATION",
        )

    # Enforce budget — NEVER silently override; require explicit server-recorded authorization
    budget_override_used = False
    if current_effective_budget is not None and live_total_paise > current_effective_budget:
        authorized = (
            conf.budget_override_authorized_at is not None
            and conf.budget_override_amount_paise is not None
            and conf.budget_override_amount_paise >= live_total_paise
        )
        if not authorized:
            raise CommerceError(
                ErrorCode.BUDGET_OVERRIDE_REQUIRED,
                f"Order total ({live_total_paise} paise) exceeds your budget "
                f"({current_effective_budget} paise). Explicit one-time authorization is required.",
                http_status=409,
                policy_rule="POL-BUDGET",
                details={
                    "order_total_paise": live_total_paise,
                    "effective_budget_paise": current_effective_budget,
                    "shortfall_paise": live_total_paise - current_effective_budget,
                },
            )
        budget_override_used = True

    # Enforce >₹2,000 server-validated secondary acknowledgement (NO trivially spoofed bool!)
    big_order_acked = False
    if live_total_paise > settings.big_order_threshold_paise:
        if (
            conf.big_order_acked_at is None
            or not conf.big_order_ack_token_hash
            or not big_order_ack_token
            or not hmac.compare_digest(
                hash_token(big_order_ack_token), conf.big_order_ack_token_hash
            )
        ):
            raise CommerceError(
                ErrorCode.BIG_ORDER_ACK_REQUIRED,
                "Orders above ₹2,000 require a separate server-validated acknowledgement "
                "token from /api/orders/acknowledge-high-value.",
                http_status=409,
                policy_rule="POL-BIG-ORDER",
                details={
                    "order_total_paise": live_total_paise,
                    "threshold_paise": settings.big_order_threshold_paise,
                },
            )
        big_order_acked = True

    # Phase 8B Req 6: Revalidate delivery ETA BEFORE consuming the confirmation token!
    eta = estimate_eta(
        origin_lat=restaurant.lat,
        origin_lng=restaurant.lng,
        dest_lat=addr.lat,
        dest_lng=addr.lng,
        prep_times=prep_times,
        road_factor=settings.simulated_road_factor,
        speed_kmh=settings.simulated_travel_speed_kmh,
        min_travel_minutes=settings.simulated_min_travel_minutes,
    )
    if max_eta_limit is not None and eta.eta_minutes > max_eta_limit:
        raise CommerceError(
            ErrorCode.ETA_EXCEEDED,
            f"Estimated delivery time ({eta.eta_minutes} min) exceeds your requested limit "
            f"({max_eta_limit} min).",
            http_status=400,
            policy_rule="POL-ETA",
            details={"eta_minutes": eta.eta_minutes, "max_eta_minutes": max_eta_limit},
        )
    if eta.eta_minutes > conf.eta_minutes:
        raise CommerceError(
            ErrorCode.CONFIRMATION_SUPERSEDED,
            f"Delivery ETA increased after preview ({conf.eta_minutes} → {eta.eta_minutes} min). "
            "Please preview your order again.",
            http_status=409,
            policy_rule="POL-ETA",
            details={"preview_eta_minutes": conf.eta_minutes, "live_eta_minutes": eta.eta_minutes},
        )

    # Atomically consume confirmation token strictly once
    consume_res = await db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == conf.id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
            OrderConfirmation.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(OrderConfirmation.id)
    )
    if consume_res.scalar_one_or_none() is None:
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Confirmation ID could not be consumed (expired or already used).",
            http_status=409,
            policy_rule="POL-REPLAY",
        )

    order = Order(
        order_number=_generate_order_number(),
        user_id=user_id,
        restaurant_id=restaurant.id,
        address_id=addr.id,
        delivery_address_snapshot={
            "id": str(addr.id),
            "label": addr.label,
            "address_line": addr.address_line,
            "city": addr.city,
            "lat": addr.lat,
            "lng": addr.lng,
        },
        confirmation_id=conf.id,  # Independent DB UNIQUE backstop!
        status=OrderStatus.PLACED,
        subtotal_paise=live_total_paise,
        total_paise=live_total_paise,
        eta_minutes=eta.eta_minutes,
        big_order_ack=big_order_acked,
        budget_override_used=budget_override_used,
        placed_at=now,
        next_transition_at=now + timedelta(seconds=settings.order_sim_step_seconds),
        updated_at=now,
    )
    db.add(order)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise CommerceError(
            ErrorCode.CONFIRMATION_ALREADY_USED,
            "Order already exists for this confirmation ID.",
            http_status=409,
            policy_rule="POL-REPLAY",
        ) from exc

    for item in live_snapshot:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item["dish_id"],
                dish_name_snapshot=item["name"],
                unit_price_paise=item["unit_price_paise"],
                quantity=item["quantity"],
                line_total_paise=item["line_total_paise"],
            )
        )

    db.add(
        OrderEvent(
            order_id=order.id,
            status=OrderStatus.PLACED,
            message="Order placed successfully (simulated delivery tracking).",
            actor="user",
            metadata_json={"total_paise": live_total_paise},
        )
    )

    # Clear cart and increment version atomically in same transaction.
    # Phase 8B Req 1: Retain spoken/session safety constraints (allergens, diet) after checkout;
    # clear only one-time per-order budget & ETA caps.
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    prev_pol = dict(cart.effective_policy_json or {})
    retained_pol = {k: prev_pol[k] for k in ("allergens", "diet") if k in prev_pol}
    cart.effective_policy_json = retained_pol
    cart.policy_version += 1
    cart.version += 1
    cart.updated_at = now

    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="order.place",
        resource_type="order",
        resource_id=str(order.id),
        outcome="ALLOW",
        details={
            "order_number": order.order_number,
            "total_paise": live_total_paise,
            "big_order_ack": big_order_acked,
            "budget_override_used": budget_override_used,
        },
    )
    await db.commit()
    return await _load_order_response(db, order)


async def track_order(
    db: AsyncSession,
    *,
    user_id: UUID,
    order_id: UUID,
) -> OrderResponse:
    """Owner-scoped order lookup returning full persisted event timeline."""
    order = (
        await db.execute(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    ).scalar_one_or_none()
    if order is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Order not found.", http_status=404)
    return await _load_order_response(db, order)


async def list_orders(
    db: AsyncSession,
    *,
    user_id: UUID,
    limit: int = 20,
    offset: int = 0,
) -> list[OrderResponse]:
    orders = (
        (
            await db.execute(
                select(Order)
                .where(Order.user_id == user_id)
                .order_by(Order.placed_at.desc())
                .limit(min(limit, 50))
                .offset(max(offset, 0))
            )
        )
        .scalars()
        .all()
    )
    return [await _load_order_response(db, o) for o in orders]


async def cancel_order(
    db: AsyncSession,
    *,
    user_id: UUID,
    order_id: UUID,
    reason: str | None = None,
    request_id: str = "internal",
) -> OrderResponse:
    """Cancel owner-scoped order strictly before OUT_FOR_DELIVERY."""
    order = (
        await db.execute(
            select(Order).where(Order.id == order_id, Order.user_id == user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if order is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Order not found.", http_status=404)

    if order.status not in CANCELLABLE_STATUSES:
        cur_val = order.status.value
        await db.rollback()
        raise CommerceError(
            ErrorCode.ORDER_NOT_CANCELLABLE,
            f"Order cannot be cancelled while in status '{cur_val}'. "
            "Cancellation is only allowed before 'out_for_delivery'.",
            http_status=409,
            policy_rule="POL-LIFECYCLE",
            details={"current_status": cur_val},
        )

    now = utc_now()
    prev = order.status
    order.status = OrderStatus.CANCELLED
    order.cancel_reason = reason or "Cancelled by user."
    order.cancelled_at = now
    order.next_transition_at = None
    order.updated_at = now

    db.add(
        OrderEvent(
            order_id=order.id,
            status=OrderStatus.CANCELLED,
            message=f"Order cancelled from '{prev.value}'. Reason: {order.cancel_reason}",
            actor="user",
            metadata_json={"previous_status": prev.value},
        )
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="order.cancel",
        resource_type="order",
        resource_id=str(order.id),
        outcome="ALLOW",
        details={"previous_status": prev.value},
    )
    await db.commit()
    return await _load_order_response(db, order)


async def advance_order_status(
    db: AsyncSession,
    *,
    order_id: UUID,
    target_status: OrderStatus,
    message: str | None = None,
    actor: str = "system_simulator",
    step_seconds: int = 15,
) -> OrderResponse:
    """Apply a single legal state-machine transition with duplicate-event DB protection."""
    order = (
        await db.execute(select(Order).where(Order.id == order_id).with_for_update())
    ).scalar_one_or_none()
    if order is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Order not found.", http_status=404)

    if target_status not in ALLOWED_TRANSITIONS.get(order.status, set()):
        from_val = order.status.value
        await db.rollback()
        raise CommerceError(
            ErrorCode.ILLEGAL_STATE_TRANSITION,
            f"Illegal transition from '{from_val}' to '{target_status.value}'.",
            http_status=409,
            details={"from": from_val, "to": target_status.value},
        )

    now = utc_now()
    order.status = target_status
    order.updated_at = now
    if target_status == OrderStatus.ACCEPTED:
        order.accepted_at = now
        order.next_transition_at = now + timedelta(seconds=step_seconds)
    elif target_status == OrderStatus.PREPARING:
        order.preparing_at = now
        order.next_transition_at = now + timedelta(seconds=step_seconds)
    elif target_status == OrderStatus.OUT_FOR_DELIVERY:
        order.out_for_delivery_at = now
        order.next_transition_at = now + timedelta(seconds=step_seconds)
    elif target_status == OrderStatus.DELIVERED:
        order.delivered_at = now
        order.next_transition_at = None
    elif target_status == OrderStatus.CANCELLED:
        order.cancelled_at = now
        order.next_transition_at = None

    db.add(
        OrderEvent(
            order_id=order.id,
            status=target_status,
            message=message or f"Order transitioned to '{target_status.value}' (simulated).",
            actor=actor,
        )
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise CommerceError(
            ErrorCode.DUPLICATE_TRANSITION_EVENT,
            f"Transition event for '{target_status.value}' already recorded.",
            http_status=409,
        ) from exc

    return await _load_order_response(db, order)


async def process_due_order_transitions(
    db: AsyncSession,
    *,
    step_seconds: int = 15,
    batch_size: int = 25,
) -> int:
    """Restart-safe simulator tick advancing due orders via FOR UPDATE SKIP LOCKED."""
    now = utc_now()
    due_orders = (
        (
            await db.execute(
                select(Order)
                .where(
                    Order.status.notin_([OrderStatus.DELIVERED, OrderStatus.CANCELLED]),
                    Order.next_transition_at.is_not(None),
                    Order.next_transition_at <= now,
                )
                .order_by(Order.next_transition_at.asc())
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )

    advanced = 0
    for order in due_orders:
        nxt = NEXT_SIMULATED_STATUS.get(order.status)
        if nxt is None:
            order.next_transition_at = None
            continue
        target_status, msg = nxt
        order.status = target_status
        order.updated_at = now
        if target_status == OrderStatus.ACCEPTED:
            order.accepted_at = now
            order.next_transition_at = now + timedelta(seconds=step_seconds)
        elif target_status == OrderStatus.PREPARING:
            order.preparing_at = now
            order.next_transition_at = now + timedelta(seconds=step_seconds)
        elif target_status == OrderStatus.OUT_FOR_DELIVERY:
            order.out_for_delivery_at = now
            order.next_transition_at = now + timedelta(seconds=step_seconds)
        elif target_status == OrderStatus.DELIVERED:
            order.delivered_at = now
            order.next_transition_at = None

        db.add(
            OrderEvent(
                order_id=order.id,
                status=target_status,
                message=msg,
                actor="system_simulator",
            )
        )
        advanced += 1

    if advanced or due_orders:
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            return 0
    return advanced
