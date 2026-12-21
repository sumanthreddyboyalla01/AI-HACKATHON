"""Enhanced preference memory derived STRICTLY from authorized historical orders (Stage G).

- Respects user's `personalization_enabled` toggle.
- Never invents purchase history or infers medical conditions / sensitive attributes.
- Every reorder suggestion must still pass current diet, allergen, budget & confirmation checks.
"""

from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Dish, Order, OrderItem, OrderStatus, Restaurant, UserProfile


def _empty_preferences(*, enabled: bool) -> dict[str, Any]:
    return {
        "personalization_enabled": enabled,
        "order_count": 0,
        "top_dishes": [],
        "favorite_dishes": [],
        "top_restaurants": [],
        "favorite_restaurants": [],
        "preferred_cuisines": [],
        "avg_order_paise": None,
        "min_order_paise": None,
        "max_order_paise": None,
        "preferred_spice_level": None,
        "last_order": None,
        "recent_orders": [],
    }


async def derive_user_order_preferences(db: AsyncSession, *, user_id: UUID) -> dict[str, Any]:
    """Summarize real authorized order history (never invents preferences)."""
    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one_or_none()
    if profile is not None and not profile.personalization_enabled:
        return _empty_preferences(enabled=False)

    orders = (
        (
            await db.execute(
                select(Order)
                .where(Order.user_id == user_id, Order.status != OrderStatus.CANCELLED)
                .order_by(Order.placed_at.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )

    if not orders:
        return _empty_preferences(enabled=True)

    rest_ids = list({o.restaurant_id for o in orders})
    rest_map = {
        r.id: r
        for r in (await db.execute(select(Restaurant).where(Restaurant.id.in_(rest_ids))))
        .scalars()
        .all()
    }
    order_ids = [o.id for o in orders]
    items = (
        (await db.execute(select(OrderItem).where(OrderItem.order_id.in_(order_ids))))
        .scalars()
        .all()
    )
    dish_ids = list({it.dish_id for it in items})
    dish_map = {
        d.id: d
        for d in (await db.execute(select(Dish).where(Dish.id.in_(dish_ids)))).scalars().all()
    }

    items_by_order: dict[UUID, list[OrderItem]] = {oid: [] for oid in order_ids}
    dish_counter: Counter[tuple[str, str]] = Counter()
    cuisine_counter: Counter[str] = Counter()
    spice_samples: list[int] = []

    for it in items:
        items_by_order[it.order_id].append(it)
        dish_counter[(it.dish_id, it.dish_name_snapshot)] += it.quantity
        dish_obj = dish_map.get(it.dish_id)
        if dish_obj is not None and dish_obj.spice_level > 0:
            spice_samples.extend([dish_obj.spice_level] * it.quantity)

    rest_counter = Counter(o.restaurant_id for o in orders)
    for rid, cnt in rest_counter.items():
        if rid in rest_map:
            cuisine_counter[rest_map[rid].cuisine] += cnt

    totals = [o.total_paise for o in orders]
    avg_paise = sum(totals) // len(totals)
    pref_spice = round(sum(spice_samples) / len(spice_samples)) if spice_samples else None

    fav_rests = [
        {
            "restaurant_id": rid,
            "name": rest_map[rid].name if rid in rest_map else rid,
            "cuisine": rest_map[rid].cuisine if rid in rest_map else None,
            "order_count": cnt,
            "count": cnt,
        }
        for rid, cnt in rest_counter.most_common(3)
    ]
    fav_dishes = [
        {"dish_id": did, "name": dname, "total_qty": cnt, "count": cnt}
        for (did, dname), cnt in dish_counter.most_common(5)
    ]
    pref_cuisines = [
        {"cuisine": cname, "order_count": cnt} for cname, cnt in cuisine_counter.most_common(3)
    ]

    latest = orders[0]
    latest_items = [
        {
            "dish_id": it.dish_id,
            "name": it.dish_name_snapshot,
            "quantity": it.quantity,
            "unit_price_paise": it.unit_price_paise,
        }
        for it in items_by_order.get(latest.id, [])
    ]
    recent_orders = [
        {
            "order_id": str(o.id),
            "order_number": o.order_number,
            "restaurant_name": rest_map[o.restaurant_id].name
            if o.restaurant_id in rest_map
            else o.restaurant_id,
            "total_paise": o.total_paise,
            "status": o.status.value,
            "placed_at": o.placed_at.isoformat(),
        }
        for o in orders[:5]
    ]

    return {
        "personalization_enabled": True,
        "order_count": len(orders),
        "top_dishes": fav_dishes,
        "favorite_dishes": fav_dishes,
        "top_restaurants": fav_rests,
        "favorite_restaurants": fav_rests,
        "preferred_cuisines": pref_cuisines,
        "avg_order_paise": avg_paise,
        "min_order_paise": min(totals),
        "max_order_paise": max(totals),
        "preferred_spice_level": pref_spice,
        "last_order": {
            "order_id": str(latest.id),
            "order_number": latest.order_number,
            "restaurant_id": latest.restaurant_id,
            "restaurant_name": (
                rest_map[latest.restaurant_id].name
                if latest.restaurant_id in rest_map
                else latest.restaurant_id
            ),
            "status": latest.status.value,
            "total_paise": latest.total_paise,
            "items": latest_items,
            "placed_at": latest.placed_at.isoformat(),
        },
        "recent_orders": recent_orders,
    }
