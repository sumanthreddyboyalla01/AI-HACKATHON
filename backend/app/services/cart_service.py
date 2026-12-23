"""Pure owner-scoped cart service with versioning, safe substitution & confirmation invalidation.

Canonical lock order across all transactions (deadlock prevention):
  1. user_profiles (FOR SHARE)
  2. carts (FOR UPDATE)
  3. order_confirmations (FOR UPDATE / UPDATE)
  4. restaurants (FOR SHARE)
  5. dishes (FOR SHARE, ascending by dish_id)
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import CommerceError, ErrorCode
from app.db.base import utc_now
from app.models.entities import (
    Cart,
    CartItem,
    Dish,
    DishSafetyMetadata,
    OrderConfirmation,
    Restaurant,
    UserAddress,
    UserProfile,
)
from app.schemas.commerce import (
    CartItemView,
    CartRestaurantView,
    CartViewResponse,
)
from app.services.audit import record_audit_event
from app.services.eta import estimate_eta
from app.services.policy_engine import (
    assert_dish_orderable,
    assert_serviceable_city,
    compute_canonical_subtotal_paise,
    evaluate_dish_safety,
    resolve_effective_cart_constraints,
)

MAX_ITEM_QTY = 50


async def _lock_profile(db: AsyncSession, user_id: UUID) -> UserProfile:
    profile = (
        await db.execute(
            select(UserProfile).where(UserProfile.user_id == user_id).with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "User profile not found.", http_status=404)
    return profile


async def _lock_or_create_cart(db: AsyncSession, user_id: UUID) -> Cart:
    cart = (
        await db.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if cart is None:
        cart = Cart(user_id=user_id, version=1)
        db.add(cart)
        await db.flush()
    return cart


async def _invalidate_open_confirmations(
    db: AsyncSession, *, user_id: UUID, cart_id: UUID, reason: str
) -> int:
    now = utc_now()
    res = await db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.cart_id == cart_id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=now, invalidation_reason=reason)
    )
    return int(res.rowcount or 0)


async def _load_dish_with_restaurant(
    db: AsyncSession, dish_id: str
) -> tuple[Dish, Restaurant, DishSafetyMetadata | None]:
    row = (
        await db.execute(
            select(Dish, Restaurant, DishSafetyMetadata)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.id == dish_id)
        )
    ).first()
    if row is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND,
            f"Dish '{dish_id}' was not found.",
            http_status=404,
        )
    dish, restaurant, meta = row
    return dish, restaurant, meta


async def _build_cart_view(
    db: AsyncSession,
    *,
    user_id: UUID,
    cart: Cart,
    profile: UserProfile,
    settings: Settings,
    address_id: UUID | None = None,
    invalidated_confirmations: int = 0,
) -> CartViewResponse:
    rows = (
        await db.execute(
            select(CartItem, Dish, DishSafetyMetadata)
            .join(Dish, Dish.id == CartItem.dish_id)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.dish_id.asc())
        )
    ).all()

    restaurant_view: CartRestaurantView | None = None
    restaurant_obj: Restaurant | None = None
    if cart.restaurant_id is not None:
        restaurant_obj = await db.get(Restaurant, cart.restaurant_id)
        if restaurant_obj is not None:
            restaurant_view = CartRestaurantView(
                id=restaurant_obj.id,
                name=restaurant_obj.name,
                is_open=restaurant_obj.is_open,
                open_hours=restaurant_obj.open_hours,
                city=restaurant_obj.city,
            )

    items: list[CartItemView] = []
    pairs: list[tuple[int, int]] = []
    prep_times: list[int] = []

    for ci, dish, meta in rows:
        ev = evaluate_dish_safety(
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=(list(meta.inferred_potential_allergens) if meta else None),
            dish_advisory_notes=list(meta.advisory_notes) if meta else None,
            user_diet=profile.diet,
            user_allergens=list(profile.allergens),
            restaurant_is_open=restaurant_obj.is_open if restaurant_obj else False,
        )
        line_paise = dish.price_paise * ci.quantity
        pairs.append((dish.price_paise, ci.quantity))
        prep_times.append(dish.prep_minutes)
        items.append(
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

    subtotal_paise = compute_canonical_subtotal_paise(pairs) if pairs else 0
    eta_minutes: int | None = None
    if restaurant_obj is not None and prep_times:
        addr_stmt = select(UserAddress).where(UserAddress.user_id == user_id)
        if address_id is not None:
            addr_stmt = addr_stmt.where(UserAddress.id == address_id)
        else:
            addr_stmt = addr_stmt.order_by(
                UserAddress.is_default.desc(), UserAddress.created_at.asc()
            ).limit(1)
        addr = (await db.execute(addr_stmt)).scalar_one_or_none()
        if addr is not None:
            eta_minutes = estimate_eta(
                origin_lat=restaurant_obj.lat,
                origin_lng=restaurant_obj.lng,
                dest_lat=addr.lat,
                dest_lng=addr.lng,
                prep_times=prep_times,
                road_factor=settings.simulated_road_factor,
                speed_kmh=settings.simulated_travel_speed_kmh,
                min_travel_minutes=settings.simulated_min_travel_minutes,
            ).eta_minutes

    budget_paise = profile.budget_paise
    budget_remaining = (budget_paise - subtotal_paise) if budget_paise is not None else None
    exceeds_budget = budget_paise is not None and subtotal_paise > budget_paise

    now = datetime.now(UTC)
    active_conf = (
        await db.scalar(
            select(func.count())
            .select_from(OrderConfirmation)
            .where(
                OrderConfirmation.user_id == user_id,
                OrderConfirmation.cart_id == cart.id,
                OrderConfirmation.cart_version == cart.version,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.invalidated_at.is_(None),
                OrderConfirmation.expires_at > now,
            )
        )
        or 0
    )

    return CartViewResponse(
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant=restaurant_view,
        items=items,
        item_count=sum(i.quantity for i in items),
        subtotal_paise=subtotal_paise,
        total_paise=subtotal_paise,
        total_inr=round(subtotal_paise / 100.0, 2),
        eta_minutes=eta_minutes,
        budget_paise=budget_paise,
        budget_remaining_paise=budget_remaining,
        exceeds_budget=exceeds_budget,
        requires_big_order_ack=subtotal_paise > settings.big_order_threshold_paise,
        big_order_threshold_paise=settings.big_order_threshold_paise,
        invalidated_confirmations=invalidated_confirmations,
        active_confirmation_valid=active_conf > 0,
    )


async def view_cart(
    db: AsyncSession,
    *,
    user_id: UUID,
    settings: Settings,
    address_id: UUID | None = None,
) -> CartViewResponse:
    profile = await _lock_profile(db, user_id)
    cart = (await db.execute(select(Cart).where(Cart.user_id == user_id))).scalar_one_or_none()
    if cart is None:
        cart = Cart(user_id=user_id, version=1)
        db.add(cart)
        await db.flush()
    view = await _build_cart_view(
        db, user_id=user_id, cart=cart, profile=profile, settings=settings, address_id=address_id
    )
    await db.commit()
    return view


async def add_to_cart(
    db: AsyncSession,
    *,
    user_id: UUID,
    dish_id: str,
    quantity: int,
    replace_cart: bool,
    settings: Settings,
    request_id: str = "internal",
) -> CartViewResponse:
    """Validate safety policies BEFORE mutating cart; preserve prior cart on any failure."""
    if not (1 <= quantity <= MAX_ITEM_QTY):
        raise CommerceError(
            ErrorCode.VALIDATION_ERROR,
            f"Quantity must be between 1 and {MAX_ITEM_QTY}.",
            http_status=422,
        )

    # Validate dish/restaurant/policy FIRST before touching existing cart!
    profile = await _lock_profile(db, user_id)
    cart = await _lock_or_create_cart(db, user_id)
    dish, restaurant, meta = await _load_dish_with_restaurant(db, dish_id)

    eff_diet, eff_allergens, eff_budget, _max_eta = resolve_effective_cart_constraints(
        profile_diet=profile.diet,
        profile_allergens=list(profile.allergens),
        profile_budget_paise=profile.budget_paise,
        cart_policy=cart.effective_policy_json,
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

    # Resolve target delivery city (default address city if set, else profile city) (TG-05)
    default_addr = (
        await db.execute(
            select(UserAddress.city)
            .where(UserAddress.user_id == user_id)
            .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    delivery_city = default_addr or profile.city
    assert_serviceable_city(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        restaurant_city=restaurant.city,
        delivery_city=delivery_city,
    )

    # Enforce active request-level budget ceiling on cart mutation (TG-01)
    req_budget = (cart.effective_policy_json or {}).get("max_budget_paise")
    if req_budget is not None:
        other_rows = (
            await db.execute(
                select(CartItem, Dish)
                .join(Dish, Dish.id == CartItem.dish_id)
                .where(
                    CartItem.cart_id == cart.id,
                    CartItem.dish_id != dish.id,
                )
            )
        ).all()
        other_sum = sum(ci.quantity * d.price_paise for ci, d in other_rows)
        cur_item_qty = (
            await db.scalar(
                select(CartItem.quantity).where(
                    CartItem.cart_id == cart.id, CartItem.dish_id == dish.id
                )
            )
            or 0
        )
        base_sum = (
            0
            if (cart.restaurant_id and cart.restaurant_id != restaurant.id and replace_cart)
            else other_sum
        )
        new_sum = base_sum + (cur_item_qty + quantity) * dish.price_paise
        if new_sum > int(req_budget):
            raise CommerceError(
                ErrorCode.BUDGET_EXCEEDED,
                f"Adding '{dish.name}' brings total to {new_sum} paise, exceeding your active "
                f"request budget of {int(req_budget)} paise.",
                http_status=400,
                policy_rule="POL-BUDGET",
                details={"projected_total_paise": new_sum, "effective_budget_paise": eff_budget},
            )

    if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id:
        if not replace_cart:
            raise CommerceError(
                ErrorCode.CART_RESTAURANT_CONFLICT,
                f"Your cart contains items from {cart.restaurant_id}. "
                f"Set replace_cart=true to switch to {restaurant.id}.",
                http_status=409,
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )
        await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = restaurant.id
    elif cart.restaurant_id is None:
        cart.restaurant_id = restaurant.id

    existing_item = (
        await db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id)
        )
    ).scalar_one_or_none()
    if existing_item is not None:
        new_qty = existing_item.quantity + quantity
        if new_qty > MAX_ITEM_QTY:
            raise CommerceError(
                ErrorCode.VALIDATION_ERROR,
                f"Combined quantity for '{dish.name}' cannot exceed {MAX_ITEM_QTY}.",
                http_status=422,
            )
        existing_item.quantity = new_qty
        existing_item.updated_at = utc_now()
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

    cart.version += 1
    cart.updated_at = utc_now()
    await db.flush()

    invalidated = await _invalidate_open_confirmations(
        db, user_id=user_id, cart_id=cart.id, reason="CART_MODIFIED"
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="cart.add",
        resource_type="cart",
        resource_id=str(cart.id),
        outcome="ALLOW",
        details={
            "dish_id": dish.id,
            "quantity": quantity,
            "cart_version": cart.version,
            "invalidated_confirmations": invalidated,
        },
    )
    view = await _build_cart_view(
        db,
        user_id=user_id,
        cart=cart,
        profile=profile,
        settings=settings,
        invalidated_confirmations=invalidated,
    )
    await db.commit()
    return view


async def update_cart_item(
    db: AsyncSession,
    *,
    user_id: UUID,
    dish_id: str,
    quantity: int,
    settings: Settings,
    request_id: str = "internal",
) -> CartViewResponse:
    if not (1 <= quantity <= MAX_ITEM_QTY):
        raise CommerceError(
            ErrorCode.VALIDATION_ERROR,
            f"Quantity must be between 1 and {MAX_ITEM_QTY}.",
            http_status=422,
        )

    profile = await _lock_profile(db, user_id)
    cart = await _lock_or_create_cart(db, user_id)
    item = (
        await db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND,
            f"Dish '{dish_id}' is not in your cart.",
            http_status=404,
        )

    # Re-validate safety AND active request budget before allowing quantity change
    dish, restaurant, meta = await _load_dish_with_restaurant(db, dish_id)
    eff_diet, eff_allergens, _eff_budget, _max_eta = resolve_effective_cart_constraints(
        profile_diet=profile.diet,
        profile_allergens=list(profile.allergens),
        profile_budget_paise=profile.budget_paise,
        cart_policy=cart.effective_policy_json,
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
    req_budget = (cart.effective_policy_json or {}).get("max_budget_paise")
    if req_budget is not None:
        other_rows = (
            await db.execute(
                select(CartItem, Dish)
                .join(Dish, Dish.id == CartItem.dish_id)
                .where(CartItem.cart_id == cart.id, CartItem.dish_id != dish_id)
            )
        ).all()
        projected_total = sum(ci.quantity * d.price_paise for ci, d in other_rows) + (
            quantity * dish.price_paise
        )
        if projected_total > int(req_budget):
            raise CommerceError(
                ErrorCode.BUDGET_EXCEEDED,
                f"Updating '{dish.name}' to qty {quantity} brings total to {projected_total} "
                f"paise, exceeding your active request budget of {int(req_budget)} paise.",
                http_status=400,
                policy_rule="POL-BUDGET",
                details={
                    "projected_total_paise": projected_total,
                    "effective_budget_paise": int(req_budget),
                },
            )

    item.quantity = quantity
    item.updated_at = utc_now()
    cart.version += 1
    cart.updated_at = utc_now()
    await db.flush()

    invalidated = await _invalidate_open_confirmations(
        db, user_id=user_id, cart_id=cart.id, reason="CART_MODIFIED"
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="cart.update",
        resource_type="cart",
        resource_id=str(cart.id),
        outcome="ALLOW",
        details={"dish_id": dish_id, "quantity": quantity, "cart_version": cart.version},
    )
    view = await _build_cart_view(
        db,
        user_id=user_id,
        cart=cart,
        profile=profile,
        settings=settings,
        invalidated_confirmations=invalidated,
    )
    await db.commit()
    return view


async def remove_cart_item(
    db: AsyncSession,
    *,
    user_id: UUID,
    dish_id: str,
    settings: Settings,
    request_id: str = "internal",
) -> CartViewResponse:
    profile = await _lock_profile(db, user_id)
    cart = await _lock_or_create_cart(db, user_id)
    item = (
        await db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND,
            f"Dish '{dish_id}' is not in your cart.",
            http_status=404,
        )

    await db.delete(item)
    await db.flush()
    remaining = (
        await db.scalar(
            select(func.count()).select_from(CartItem).where(CartItem.cart_id == cart.id)
        )
        or 0
    )
    if remaining == 0:
        cart.restaurant_id = None
    cart.version += 1
    cart.updated_at = utc_now()
    await db.flush()

    invalidated = await _invalidate_open_confirmations(
        db, user_id=user_id, cart_id=cart.id, reason="CART_MODIFIED"
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="cart.remove",
        resource_type="cart",
        resource_id=str(cart.id),
        outcome="ALLOW",
        details={"dish_id": dish_id, "cart_version": cart.version},
    )
    view = await _build_cart_view(
        db,
        user_id=user_id,
        cart=cart,
        profile=profile,
        settings=settings,
        invalidated_confirmations=invalidated,
    )
    await db.commit()
    return view


async def clear_cart(
    db: AsyncSession,
    *,
    user_id: UUID,
    settings: Settings,
    request_id: str = "internal",
) -> CartViewResponse:
    profile = await _lock_profile(db, user_id)
    cart = await _lock_or_create_cart(db, user_id)
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    # Phase 8B Req 1: Preserve active conversational safety constraints across cart clearing!
    cart.version += 1
    cart.updated_at = utc_now()
    await db.flush()

    invalidated = await _invalidate_open_confirmations(
        db, user_id=user_id, cart_id=cart.id, reason="CART_CLEARED"
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="cart.clear",
        resource_type="cart",
        resource_id=str(cart.id),
        outcome="ALLOW",
        details={"cart_version": cart.version},
    )
    view = await _build_cart_view(
        db,
        user_id=user_id,
        cart=cart,
        profile=profile,
        settings=settings,
        invalidated_confirmations=invalidated,
    )
    await db.commit()
    return view


async def substitute_cart_item(
    db: AsyncSession,
    *,
    user_id: UUID,
    old_dish_id: str,
    new_dish_id: str,
    quantity: int | None,
    settings: Settings,
    request_id: str = "internal",
) -> CartViewResponse:
    """Atomically substitute one cart dish for another; NEVER destroy old item on failure."""
    profile = await _lock_profile(db, user_id)
    cart = await _lock_or_create_cart(db, user_id)

    old_item = (
        await db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == old_dish_id)
        )
    ).scalar_one_or_none()
    if old_item is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND,
            f"Dish '{old_dish_id}' is not in your cart.",
            http_status=404,
        )

    target_qty = quantity if quantity is not None else old_item.quantity
    if not (1 <= target_qty <= MAX_ITEM_QTY):
        raise CommerceError(
            ErrorCode.VALIDATION_ERROR,
            f"Quantity must be between 1 and {MAX_ITEM_QTY}.",
            http_status=422,
        )

    # Validate replacement dish completely BEFORE mutating existing cart!
    new_dish, new_rest, new_meta = await _load_dish_with_restaurant(db, new_dish_id)
    default_addr = (
        await db.execute(
            select(UserAddress.city)
            .where(UserAddress.user_id == user_id)
            .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    assert_serviceable_city(
        restaurant_id=new_rest.id,
        restaurant_name=new_rest.name,
        restaurant_city=new_rest.city,
        delivery_city=default_addr or profile.city,
    )
    eff_diet, eff_allergens, _eff_budget, _max_eta = resolve_effective_cart_constraints(
        profile_diet=profile.diet,
        profile_allergens=list(profile.allergens),
        profile_budget_paise=profile.budget_paise,
        cart_policy=cart.effective_policy_json,
    )
    assert_dish_orderable(
        dish_id=new_dish.id,
        dish_name=new_dish.name,
        dish_veg_type=new_dish.veg_type,
        dish_jain_friendly=new_dish.jain_friendly,
        dish_raw_allergens=list(new_dish.allergens),
        dish_inferred_allergens=list(new_meta.inferred_potential_allergens) if new_meta else None,
        user_diet=eff_diet,
        user_allergens=eff_allergens,
        restaurant_id=new_rest.id,
        restaurant_name=new_rest.name,
        restaurant_is_open=new_rest.is_open,
    )

    # Phase 8B Req 3: Enforce active request budget ceiling on substitution BEFORE mutation!
    req_budget = (cart.effective_policy_json or {}).get("max_budget_paise")
    if req_budget is not None:
        other_rows = (
            await db.execute(
                select(CartItem, Dish)
                .join(Dish, Dish.id == CartItem.dish_id)
                .where(
                    CartItem.cart_id == cart.id,
                    CartItem.dish_id.notin_([old_dish_id, new_dish_id]),
                )
            )
        ).all()
        existing_new_qty = (
            0
            if old_dish_id == new_dish_id
            else (
                await db.scalar(
                    select(CartItem.quantity).where(
                        CartItem.cart_id == cart.id, CartItem.dish_id == new_dish_id
                    )
                )
                or 0
            )
        )
        projected_total = sum(ci.quantity * d.price_paise for ci, d in other_rows) + (
            (existing_new_qty + target_qty) * new_dish.price_paise
        )
        if projected_total > int(req_budget):
            raise CommerceError(
                ErrorCode.BUDGET_EXCEEDED,
                f"Substituting '{new_dish.name}' brings total to {projected_total} paise, "
                f"exceeding your active request budget of {int(req_budget)} paise.",
                http_status=400,
                policy_rule="POL-BUDGET",
                details={
                    "projected_total_paise": projected_total,
                    "effective_budget_paise": int(req_budget),
                },
            )

    # Reject cross-restaurant substitution when other items remain in the cart
    other_count = (
        await db.scalar(
            select(func.count())
            .select_from(CartItem)
            .where(CartItem.cart_id == cart.id, CartItem.dish_id != old_dish_id)
        )
        or 0
    )
    if new_rest.id != cart.restaurant_id and other_count > 0:
        raise CommerceError(
            ErrorCode.SUBSTITUTION_FAILED,
            f"Cannot substitute '{old_dish_id}' with '{new_dish_id}' from a different restaurant "
            "while other items remain in the cart.",
            http_status=409,
        )

    # Apply atomically inside the locked transaction
    if old_dish_id == new_dish_id:
        old_item.quantity = target_qty
        old_item.updated_at = utc_now()
    else:
        existing_new = (
            await db.execute(
                select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == new_dish_id)
            )
        ).scalar_one_or_none()
        await db.delete(old_item)
        if existing_new is not None:
            merged_qty = existing_new.quantity + target_qty
            if merged_qty > MAX_ITEM_QTY:
                raise CommerceError(
                    ErrorCode.VALIDATION_ERROR,
                    f"Combined quantity cannot exceed {MAX_ITEM_QTY}.",
                    http_status=422,
                )
            existing_new.quantity = merged_qty
            existing_new.updated_at = utc_now()
        else:
            db.add(CartItem(cart_id=cart.id, dish_id=new_dish_id, quantity=target_qty))
        cart.restaurant_id = new_rest.id

    cart.version += 1
    cart.updated_at = utc_now()
    await db.flush()

    invalidated = await _invalidate_open_confirmations(
        db, user_id=user_id, cart_id=cart.id, reason="CART_SUBSTITUTED"
    )
    await record_audit_event(
        db,
        request_id=request_id,
        user_id=user_id,
        action="cart.substitute",
        resource_type="cart",
        resource_id=str(cart.id),
        outcome="ALLOW",
        details={
            "old_dish_id": old_dish_id,
            "new_dish_id": new_dish_id,
            "quantity": target_qty,
            "cart_version": cart.version,
        },
    )
    view = await _build_cart_view(
        db,
        user_id=user_id,
        cart=cart,
        profile=profile,
        settings=settings,
        invalidated_confirmations=invalidated,
    )
    await db.commit()
    return view
