"""Preference memory derived STRICTLY from user's own previous authorized orders."""

from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Order, OrderItem, OrderStatus, Restaurant


async def derive_user_order_preferences(db: AsyncSession, *, user_id: UUID) -> dict[str, Any]:
    """Summarize real authorized order history (never invents preferences)."""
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
        return {
            "order_count": 0,
            "favorite_restaurants": [],
            "favorite_dishes": [],
            "last_order": None,
        }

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

    items_by_order: dict[UUID, list[OrderItem]] = {oid: [] for oid in order_ids}
    dish_counter: Counter[tuple[str, str]] = Counter()
    for it in items:
        items_by_order[it.order_id].append(it)
        dish_counter[(it.dish_id, it.dish_name_snapshot)] += it.quantity

    rest_counter = Counter(o.restaurant_id for o in orders)
    fav_rests = [
        {
            "restaurant_id": rid,
            "name": rest_map[rid].name if rid in rest_map else rid,
            "cuisine": rest_map[rid].cuisine if rid in rest_map else None,
            "order_count": cnt,
        }
        for rid, cnt in rest_counter.most_common(3)
    ]
    fav_dishes = [
        {"dish_id": did, "name": dname, "total_qty": cnt}
        for (did, dname), cnt in dish_counter.most_common(5)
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

    return {
        "order_count": len(orders),
        "favorite_restaurants": fav_rests,
        "favorite_dishes": fav_dishes,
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
    }
