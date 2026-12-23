"""Acquire catalog locks in the caller's transaction before reading checkout data."""

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Restaurant


async def locked_restaurant(db: AsyncSession, restaurant_id: str) -> Restaurant | None:
    await db.execute(
        text("SELECT public.lock_checkout_restaurant(:target)"), {"target": restaurant_id}
    )
    return await db.scalar(
        select(Restaurant)
        .where(Restaurant.id == restaurant_id)
        .execution_options(populate_existing=True)
    )


async def lock_dishes(db: AsyncSession, dish_ids: list[str]) -> None:
    await db.execute(
        text("SELECT public.lock_checkout_dishes(CAST(:targets AS text[]))"),
        {"targets": dish_ids},
    )
