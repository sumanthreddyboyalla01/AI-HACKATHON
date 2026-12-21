"""Pure catalog & search service (zero HTTP/LLM imports; shared by REST and Phase 3 MCP)."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import CommerceError, ErrorCode
from app.core.policies import DietType, normalize_allergens
from app.models.entities import (
    Dish,
    DishSafetyMetadata,
    Restaurant,
    UserAddress,
    UserProfile,
)
from app.schemas.commerce import (
    DishSummary,
    GetMenuResponse,
    MenuDishItem,
    MenuRestaurantHeader,
    RestaurantSearchItem,
    SafeAlternativeItem,
    SearchRestaurantsRequest,
    SearchRestaurantsResponse,
    UntrustedDescription,
)
from app.services.eta import estimate_eta, haversine_km
from app.services.policy_engine import (
    compute_effective_budget_paise,
    evaluate_dish_safety,
    resolve_effective_diet,
    wrap_untrusted_description,
)


async def _load_user_profile(db: AsyncSession, user_id: UUID) -> UserProfile:
    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one_or_none()
    if profile is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND,
            "User profile not found.",
            http_status=404,
        )
    return profile


async def resolve_delivery_address(
    db: AsyncSession,
    *,
    user_id: UUID,
    address_id: UUID | None,
) -> UserAddress:
    """Resolve owner-scoped delivery address (explicit ID or user's default)."""
    if address_id is not None:
        addr = (
            await db.execute(
                select(UserAddress).where(
                    UserAddress.id == address_id,
                    UserAddress.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if addr is None:
            raise CommerceError(
                ErrorCode.INVALID_ADDRESS,
                "Delivery address not found or does not belong to your account.",
                http_status=404,
                policy_rule="POL-OWNERSHIP",
            )
        return addr

    addr = (
        await db.execute(
            select(UserAddress)
            .where(UserAddress.user_id == user_id)
            .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if addr is None:
        raise CommerceError(
            ErrorCode.INVALID_ADDRESS,
            "No delivery address found on your account. Please add one first.",
            http_status=400,
        )
    return addr


async def _fetch_empty_result_suggestions(
    db: AsyncSession,
    *,
    target_city: str,
    effective_diet: DietType,
    effective_allergens: list[str],
    max_price_paise: int | None,
) -> tuple[list[str], list[SafeAlternativeItem]]:
    """Return safe open cuisines and top-3 safe dishes in target_city on empty search."""
    alt_rests = (
        (
            await db.execute(
                select(Restaurant)
                .where(
                    func.lower(Restaurant.city) == target_city.lower(),
                    Restaurant.is_open.is_(True),
                )
                .order_by(Restaurant.rating.desc(), Restaurant.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not alt_rests:
        return [], []
    alt_r_map = {r.id: r for r in alt_rests}
    alt_d_rows = (
        await db.execute(
            select(Dish, DishSafetyMetadata)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.restaurant_id.in_(list(alt_r_map.keys())))
            .order_by(Dish.rating.desc(), Dish.price_paise.asc(), Dish.id.asc())
        )
    ).all()
    seen_cuisines: set[str] = set()
    safe_alternatives: list[SafeAlternativeItem] = []
    for dish, meta in alt_d_rows:
        ev = evaluate_dish_safety(
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=(list(meta.inferred_potential_allergens) if meta else None),
            dish_advisory_notes=list(meta.advisory_notes) if meta else None,
            user_diet=effective_diet,
            user_allergens=effective_allergens,
            restaurant_is_open=True,
        )
        if not (ev.diet_compatible and not ev.allergen_conflicts):
            continue
        if max_price_paise is not None and dish.price_paise > max_price_paise:
            continue
        rest_obj = alt_r_map[dish.restaurant_id]
        seen_cuisines.add(rest_obj.cuisine)
        if len(safe_alternatives) < 3:
            safe_alternatives.append(
                SafeAlternativeItem(
                    restaurant_id=rest_obj.id,
                    restaurant_name=rest_obj.name,
                    cuisine=rest_obj.cuisine,
                    dish_id=dish.id,
                    dish_name=dish.name,
                    price_paise=dish.price_paise,
                    price_inr=round(dish.price_paise / 100.0, 2),
                    spice_level=dish.spice_level,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    rating=float(dish.rating),
                )
            )
    return sorted(seen_cuisines), safe_alternatives


async def search_restaurants(
    db: AsyncSession,
    *,
    user_id: UUID,
    params: SearchRestaurantsRequest,
    settings: Settings,
) -> SearchRestaurantsResponse:
    """Search restaurants using actual dish-level matching independent of name/cuisine."""
    profile = await _load_user_profile(db, user_id)
    address = await resolve_delivery_address(db, user_id=user_id, address_id=params.address_id)

    target_city = params.city or profile.city
    effective_diet = resolve_effective_diet(
        profile_diet=profile.diet,
        requested_diet=params.diet,
    )
    # Union profile allergens with any additional per-search exclusions (never remove profile ones)
    effective_allergens = normalize_allergens(
        list(profile.allergens) + list(params.exclude_allergens)
    )
    max_price_paise = compute_effective_budget_paise(
        profile_budget_paise=profile.budget_paise,
        per_order_limit_paise=(
            params.max_price_inr * 100 if params.max_price_inr is not None else None
        ),
    )
    min_price_paise = params.min_price_inr * 100 if params.min_price_inr is not None else None

    r_stmt = select(Restaurant).where(Restaurant.city == target_city)
    if params.open_only:
        r_stmt = r_stmt.where(Restaurant.is_open.is_(True))
    if params.cuisine:
        r_stmt = r_stmt.where(Restaurant.cuisine.ilike(params.cuisine.strip()))
    if params.min_rating is not None:
        r_stmt = r_stmt.where(Restaurant.rating >= params.min_rating)
    if params.price_band is not None:
        r_stmt = r_stmt.where(Restaurant.price_band == params.price_band)

    restaurants = (await db.execute(r_stmt)).scalars().all()
    if not restaurants:
        avail_cuisines, safe_alts = await _fetch_empty_result_suggestions(
            db,
            target_city=target_city,
            effective_diet=effective_diet,
            effective_allergens=effective_allergens,
            max_price_paise=max_price_paise,
        )
        return SearchRestaurantsResponse(
            city=target_city,
            applied_diet=effective_diet,
            applied_allergens=effective_allergens,
            applied_max_price_paise=max_price_paise,
            total_matches=0,
            limit=params.limit,
            offset=params.offset,
            results_empty_reason="NO_RESTAURANTS_MATCH_FILTERS",
            restaurants=[],
            available_cuisines_in_city=avail_cuisines,
            suggested_safe_alternatives=safe_alts,
        )

    rest_ids = [r.id for r in restaurants]
    d_rows = (
        await db.execute(
            select(Dish, DishSafetyMetadata)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.restaurant_id.in_(rest_ids))
            .order_by(Dish.id.asc())
        )
    ).all()

    dishes_by_rest: dict[str, list[tuple[Dish, DishSafetyMetadata | None]]] = {
        rid: [] for rid in rest_ids
    }
    for dish, meta in d_rows:
        dishes_by_rest[dish.restaurant_id].append((dish, meta))

    query_lower = params.query.lower().strip() if params.query else None
    query_tokens = [tok for tok in query_lower.split() if tok] if query_lower else []
    matched_items: list[RestaurantSearchItem] = []

    def _matches_query(target: str) -> bool:
        if not query_tokens:
            return True
        tl = target.lower()
        return all(tok in tl for tok in query_tokens)

    for r in restaurants:
        rest_name_or_cuisine_hit = False
        if query_tokens:
            rest_name_or_cuisine_hit = _matches_query(f"{r.name} {r.cuisine}")

        eligible_dishes: list[Dish] = []
        for dish, meta in dishes_by_rest[r.id]:
            ev = evaluate_dish_safety(
                dish_name=dish.name,
                dish_veg_type=dish.veg_type,
                dish_jain_friendly=dish.jain_friendly,
                dish_raw_allergens=list(dish.allergens),
                dish_inferred_allergens=(list(meta.inferred_potential_allergens) if meta else None),
                dish_advisory_notes=list(meta.advisory_notes) if meta else None,
                user_diet=effective_diet,
                user_allergens=effective_allergens,
                # Check eligibility independent of open status unless open_only requested
                restaurant_is_open=True,
            )
            if not (ev.diet_compatible and not ev.allergen_conflicts):
                continue
            if min_price_paise is not None and dish.price_paise < min_price_paise:
                continue
            if max_price_paise is not None and dish.price_paise > max_price_paise:
                continue
            if params.min_spice_level is not None and dish.spice_level < params.min_spice_level:
                continue
            if params.max_spice_level is not None and dish.spice_level > params.max_spice_level:
                continue
            # Match actual dishes independently of restaurant name/cuisine labels
            if query_tokens and not rest_name_or_cuisine_hit and not _matches_query(dish.name):
                continue
            eligible_dishes.append(dish)

        if not eligible_dishes:
            continue

        # Compute Haversine ETA range using eligible dish prep times
        prep_times = [d.prep_minutes for d in eligible_dishes]
        eta_min_obj = estimate_eta(
            origin_lat=r.lat,
            origin_lng=r.lng,
            dest_lat=address.lat,
            dest_lng=address.lng,
            prep_times=[min(prep_times)],
            road_factor=settings.simulated_road_factor,
            speed_kmh=settings.simulated_travel_speed_kmh,
            min_travel_minutes=settings.simulated_min_travel_minutes,
        )
        eta_max_obj = estimate_eta(
            origin_lat=r.lat,
            origin_lng=r.lng,
            dest_lat=address.lat,
            dest_lng=address.lng,
            prep_times=[max(prep_times)],
            road_factor=settings.simulated_road_factor,
            speed_kmh=settings.simulated_travel_speed_kmh,
            min_travel_minutes=settings.simulated_min_travel_minutes,
        )

        # If max_eta_minutes specified, keep only dishes whose individual ETA fits
        if params.max_eta_minutes is not None:
            eligible_dishes = [
                d
                for d in eligible_dishes
                if d.prep_minutes + eta_min_obj.travel_minutes <= params.max_eta_minutes
            ]
            if not eligible_dishes:
                continue
            prep_times = [d.prep_minutes for d in eligible_dishes]
            eta_min_minutes = min(prep_times) + eta_min_obj.travel_minutes
            eta_max_minutes = max(prep_times) + eta_min_obj.travel_minutes
        else:
            eta_min_minutes = eta_min_obj.eta_minutes
            eta_max_minutes = eta_max_obj.eta_minutes

        # Deterministic dish ranking within restaurant
        eligible_dishes.sort(key=lambda d: (-float(d.rating), d.price_paise, d.id))
        min_dish_price = min(d.price_paise for d in eligible_dishes)

        matched_items.append(
            RestaurantSearchItem(
                id=r.id,
                name=r.name,
                city=r.city,
                cuisine=r.cuisine,
                description_data=UntrustedDescription(**wrap_untrusted_description(r.description)),
                rating=float(r.rating),
                price_band=r.price_band,
                open_hours=r.open_hours,
                is_open=r.is_open,
                distance_km=eta_min_obj.distance_km,
                eta_min_minutes=eta_min_minutes,
                eta_max_minutes=eta_max_minutes,
                matching_dish_count=len(eligible_dishes),
                min_matching_price_paise=min_dish_price,
                min_matching_price_inr=round(min_dish_price / 100.0, 2),
                top_matching_dishes=[
                    DishSummary(
                        id=d.id,
                        name=d.name,
                        veg_type=d.veg_type,
                        jain_friendly=d.jain_friendly,
                        spice_level=d.spice_level,
                        price_paise=d.price_paise,
                        price_inr=round(d.price_paise / 100.0, 2),
                        prep_minutes=d.prep_minutes,
                        rating=float(d.rating),
                    )
                    for d in eligible_dishes[:5]
                ],
            )
        )

    # Deterministic sorting with restaurant ID tie-breaker
    if params.sort_by == "rating":
        matched_items.sort(key=lambda x: (-x.rating, x.eta_min_minutes, x.id))
    elif params.sort_by == "eta":
        matched_items.sort(key=lambda x: (x.eta_min_minutes, -x.rating, x.id))
    elif params.sort_by == "price":
        matched_items.sort(key=lambda x: (x.min_matching_price_paise, -x.rating, x.id))
    else:  # distance
        matched_items.sort(key=lambda x: (x.distance_km, -x.rating, x.id))

    total = len(matched_items)
    page = matched_items[params.offset : params.offset + params.limit]

    reason = None
    available_cuisines: list[str] = []
    safe_alternatives: list[SafeAlternativeItem] = []
    if total == 0:
        reason = "NO_SAFE_MATCHING_DISHES"
        available_cuisines, safe_alternatives = await _fetch_empty_result_suggestions(
            db,
            target_city=target_city,
            effective_diet=effective_diet,
            effective_allergens=effective_allergens,
            max_price_paise=max_price_paise,
        )

    return SearchRestaurantsResponse(
        city=target_city,
        applied_diet=effective_diet,
        applied_allergens=effective_allergens,
        applied_max_price_paise=max_price_paise,
        total_matches=total,
        limit=params.limit,
        offset=params.offset,
        results_empty_reason=reason,
        restaurants=page,
        available_cuisines_in_city=available_cuisines,
        suggested_safe_alternatives=safe_alternatives,
    )


async def get_menu(
    db: AsyncSession,
    *,
    user_id: UUID,
    restaurant_id: str,
    safe_only: bool = False,
    query: str | None = None,
    max_price_inr: int | None = None,
    min_spice_level: int | None = None,
    max_spice_level: int | None = None,
    address_id: UUID | None = None,
) -> GetMenuResponse:
    """Retrieve a restaurant's menu preserving original IDs and per-user safety flags."""
    profile = await _load_user_profile(db, user_id)
    address = await resolve_delivery_address(db, user_id=user_id, address_id=address_id)

    restaurant = await db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise CommerceError(
            ErrorCode.NOT_FOUND,
            f"Restaurant '{restaurant_id}' was not found.",
            http_status=404,
        )

    dist = haversine_km(restaurant.lat, restaurant.lng, address.lat, address.lng)
    rows = (
        await db.execute(
            select(Dish, DishSafetyMetadata)
            .outerjoin(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
            .where(Dish.restaurant_id == restaurant_id)
            .order_by(Dish.id.asc())
        )
    ).all()

    q_lower = query.lower().strip() if query else None
    max_price_paise = max_price_inr * 100 if max_price_inr is not None else None
    items: list[MenuDishItem] = []
    excluded_unsafe = 0

    for dish, meta in rows:
        if q_lower and q_lower not in dish.name.lower():
            continue
        if max_price_paise is not None and dish.price_paise > max_price_paise:
            continue
        if min_spice_level is not None and dish.spice_level < min_spice_level:
            continue
        if max_spice_level is not None and dish.spice_level > max_spice_level:
            continue

        ev = evaluate_dish_safety(
            dish_name=dish.name,
            dish_veg_type=dish.veg_type,
            dish_jain_friendly=dish.jain_friendly,
            dish_raw_allergens=list(dish.allergens),
            dish_inferred_allergens=(list(meta.inferred_potential_allergens) if meta else None),
            dish_advisory_notes=list(meta.advisory_notes) if meta else None,
            user_diet=profile.diet,
            user_allergens=list(profile.allergens),
            restaurant_is_open=restaurant.is_open,
        )
        is_safe = ev.diet_compatible and not ev.allergen_conflicts
        if safe_only and not is_safe:
            excluded_unsafe += 1
            continue

        items.append(
            MenuDishItem(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=sorted({a.lower() for a in dish.allergens}),
                enforced_allergens=ev.effective_allergens,
                price_paise=dish.price_paise,
                price_inr=round(dish.price_paise / 100.0, 2),
                prep_minutes=dish.prep_minutes,
                rating=float(dish.rating),
                diet_compatible=ev.diet_compatible,
                allergen_conflicts=ev.allergen_conflicts,
                orderable=ev.orderable,
                advisory_notes=ev.advisory_notes,
            )
        )

    return GetMenuResponse(
        restaurant=MenuRestaurantHeader(
            id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            is_open=restaurant.is_open,
            open_hours=restaurant.open_hours,
            rating=float(restaurant.rating),
            price_band=restaurant.price_band,
            distance_km=round(dist, 2),
            description_data=UntrustedDescription(
                **wrap_untrusted_description(restaurant.description)
            ),
        ),
        applied_diet=profile.diet,
        applied_allergens=sorted({a.lower() for a in profile.allergens}),
        dishes=items,
        excluded_unsafe_count=excluded_unsafe,
    )
