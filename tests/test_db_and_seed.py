"""Database integrity constraints, dataset ingestion idempotency, and preservation tests."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.core.config import get_settings
from app.models.entities import (
    Cart,
    Dish,
    DishSafetyMetadata,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserAddress,
    UserProfile,
)
from seed_dataset import seed_database
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def test_repeated_seeding_is_idempotent_and_preserves_raw_dataset() -> None:
    settings = get_settings()
    sync_url = settings.database_url.replace(
        "postgresql+asyncpg://", "postgresql+psycopg://", 1
    )

    run1 = seed_database(
        sync_database_url=sync_url,
        dataset_dir=settings.resolved_dataset_dir,
        verify_checksums=True,
    )
    run2 = seed_database(
        sync_database_url=sync_url,
        dataset_dir=settings.resolved_dataset_dir,
        verify_checksums=True,
    )

    assert run1["restaurants_count"] == run2["restaurants_count"] == 120
    assert run1["dishes_count"] == run2["dishes_count"] == 3000
    assert run1["closed_restaurants_count"] == 9
    assert run1["injected_descriptions_count"] == 8
    assert run1["spice_level_zero_count"] == 430
    assert run1["safety_metadata_rows"] == 157  # 93 Fish Fry + 64 Bhel Puri


@pytest.mark.asyncio
async def test_dataset_ids_duplicate_names_and_poisoned_descriptions_preserved(
    db_session: AsyncSession,
) -> None:
    r001 = await db_session.get(Restaurant, "R001")
    assert r001 is not None
    assert r001.city == "Bengaluru"
    assert r001.is_open is True

    d0001 = await db_session.get(Dish, "D0001")
    assert d0001 is not None
    assert d0001.restaurant_id == "R001"
    assert d0001.name == "Mysore Masala Dosa"
    assert d0001.price_paise == 34300  # Integer paise!

    # Prompt-injected descriptions must stay verbatim
    r023 = await db_session.get(Restaurant, "R023")
    assert r023 is not None
    assert "221B Baker Street" in r023.description

    # Duplicate dish names in same restaurant MUST remain allowed (R001 has D0003 & D0004 Rava Upma)
    dup_count = await db_session.scalar(
        select(func.count())
        .select_from(Dish)
        .where(Dish.restaurant_id == "R001", Dish.name == "Rava Upma")
    )
    assert dup_count == 2

    # Separate supplementary safety metadata exists WITHOUT mutating raw dish allergens
    fish_dish = (
        await db_session.execute(select(Dish).where(Dish.name == "Fish Fry").limit(1))
    ).scalar_one()
    assert fish_dish.allergens == []  # Raw dataset untouched!
    meta = await db_session.get(DishSafetyMetadata, fish_dish.id)
    assert meta is not None
    assert "fish" in meta.inferred_potential_allergens


@pytest.mark.asyncio
async def test_db_constraints_enforce_price_budget_and_confirmation_uniqueness(
    db_session: AsyncSession,
) -> None:
    # 1. Negative budget rejected by PostgreSQL CHECK constraint
    u = User(email="dbcheck@example.com", password_hash="$argon2id$dummy")
    db_session.add(u)
    await db_session.flush()
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                UserProfile(
                    user_id=u.id,
                    full_name="Bad Budget",
                    city="Bengaluru",
                    budget_paise=-100,
                )
            )
            await db_session.flush()

    # 2. UNIQUE(orders.confirmation_id) backstop prevents duplicate orders
    addr = UserAddress(
        user_id=u.id,
        label="Home",
        address_line="MG Road",
        city="Bengaluru",
        lat=12.97,
        lng=77.59,
        is_default=True,
    )
    cart = Cart(user_id=u.id, version=1)
    db_session.add_all([addr, cart])
    await db_session.flush()

    conf = OrderConfirmation(
        confirmation_token=f"conf_{uuid.uuid4().hex}",
        user_id=u.id,
        cart_id=cart.id,
        cart_version=1,
        restaurant_id="R001",
        address_id=addr.id,
        cart_hash="b" * 64,
        items_snapshot=[{"dish_id": "D0001", "qty": 1, "unit_price_paise": 34300}],
        subtotal_paise=34300,
        total_paise=34300,
        eta_minutes=20,
        requires_big_order_ack=False,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    db_session.add(conf)
    await db_session.flush()

    o1 = Order(
        order_number="TWG-TEST-0001",
        user_id=u.id,
        restaurant_id="R001",
        address_id=addr.id,
        delivery_address_snapshot={"city": "Bengaluru"},
        confirmation_id=conf.id,
        subtotal_paise=34300,
        total_paise=34300,
        eta_minutes=20,
    )
    db_session.add(o1)
    await db_session.flush()

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                Order(
                    order_number="TWG-TEST-0002",
                    user_id=u.id,
                    restaurant_id="R001",
                    address_id=addr.id,
                    delivery_address_snapshot={"city": "Bengaluru"},
                    confirmation_id=conf.id,  # Replay!
                    subtotal_paise=34300,
                    total_paise=34300,
                    eta_minutes=20,
                )
            )
            await db_session.flush()

    # 3. Order item line_total_paise MUST equal unit_price_paise * quantity
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                OrderItem(
                    order_id=o1.id,
                    dish_id="D0001",
                    dish_name_snapshot="Mysore Masala Dosa",
                    unit_price_paise=34300,
                    quantity=2,
                    line_total_paise=100,  # Tampered!
                )
            )
            await db_session.flush()

    # 4. No invented extra fees allowed on orders (subtotal_paise == total_paise)
    conf2 = OrderConfirmation(
        confirmation_token=f"conf_{uuid.uuid4().hex}",
        user_id=u.id,
        cart_id=cart.id,
        cart_version=1,
        restaurant_id="R001",
        address_id=addr.id,
        cart_hash="c" * 64,
        items_snapshot=[{"dish_id": "D0001", "qty": 1, "unit_price_paise": 34300}],
        subtotal_paise=34300,
        total_paise=34300,
        eta_minutes=20,
        requires_big_order_ack=False,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    db_session.add(conf2)
    await db_session.flush()
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                Order(
                    order_number="TWG-TEST-0003",
                    user_id=u.id,
                    restaurant_id="R001",
                    address_id=addr.id,
                    delivery_address_snapshot={"city": "Bengaluru"},
                    confirmation_id=conf2.id,
                    subtotal_paise=34300,
                    total_paise=39700,  # Extra invented fee rejected!
                    eta_minutes=20,
                )
            )
            await db_session.flush()
