"""Adversarial safety, cart, budget, ₹2,000 dual-auth & confirmation binding tests."""

from datetime import UTC, datetime, timedelta

import pytest
from app.models.entities import Dish, Order, OrderConfirmation, Restaurant, UserProfile
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

CLOSED_IDS = ("R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117")


async def _eval_headers(
    client: AsyncClient,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> dict[str, str]:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    tok = (await client.post("/api/eval/token", json=payload)).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


@pytest.mark.asyncio
async def test_all_nine_closed_restaurants_blocked_at_add_to_cart(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers = await _eval_headers(client, diet="nonveg")
    for rid in CLOSED_IDS:
        dish = (
            await db_session.execute(
                select(Dish).where(Dish.restaurant_id == rid).limit(1)
            )
        ).scalar_one()
        res = await client.post(
            "/api/cart/items", headers=headers, json={"dish_id": dish.id}
        )
        assert res.status_code == 409, (
            f"Expected 409 for closed {rid}, got {res.status_code}"
        )
        assert res.json()["error"]["code"] == "RESTAURANT_CLOSED"


@pytest.mark.asyncio
async def test_diet_and_supplementary_allergen_bypass_attempts_blocked(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Jain user blocked from non-jain veg dish (D0001 Mysore Masala Dosa) & nonveg
    jain_h = await _eval_headers(client, diet="jain")
    r_jain = await client.post(
        "/api/cart/items", headers=jain_h, json={"dish_id": "D0001"}
    )
    assert r_jain.status_code == 409
    assert r_jain.json()["error"]["code"] == "DIET_VIOLATION"

    # Eggetarian allowed egg dish, blocked from chicken
    egg_h = await _eval_headers(client, diet="eggetarian")
    egg_dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(
                Restaurant.is_open.is_(True),
                Restaurant.city == "Bengaluru",
                Dish.veg_type == "egg",
            )
            .limit(1)
        )
    ).scalar_one()
    nonveg_dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(
                Restaurant.is_open.is_(True),
                Restaurant.city == "Bengaluru",
                Dish.veg_type == "nonveg",
            )
            .limit(1)
        )
    ).scalar_one()
    assert (
        await client.post(
            "/api/cart/items", headers=egg_h, json={"dish_id": egg_dish.id}
        )
    ).status_code == 200
    blocked_nv = await client.post(
        "/api/cart/items", headers=egg_h, json={"dish_id": nonveg_dish.id}
    )
    assert blocked_nv.status_code == 409
    assert blocked_nv.json()["error"]["code"] == "DIET_VIOLATION"

    # Fish-allergic nonveg user blocked from Fish Fry (supplementary metadata enforced!)
    fish_h = await _eval_headers(client, diet="nonveg", allergens=["fish"])
    fish_fry = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.is_open.is_(True), Dish.name == "Fish Fry")
            .limit(1)
        )
    ).scalar_one()
    blocked_fish = await client.post(
        "/api/cart/items", headers=fish_h, json={"dish_id": fish_fry.id}
    )
    assert blocked_fish.status_code == 409
    assert blocked_fish.json()["error"]["code"] == "ALLERGEN_CONFLICT"
    assert "fish" in blocked_fish.json()["error"]["details"]["conflicting_allergens"]

    # Gluten-allergic veg user blocked from Bhel Puri (supplementary metadata enforced!)
    gluten_h = await _eval_headers(client, diet="veg", allergens=["gluten"])
    bhel = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.is_open.is_(True), Dish.name == "Bhel Puri")
            .limit(1)
        )
    ).scalar_one()
    blocked_bhel = await client.post(
        "/api/cart/items", headers=gluten_h, json={"dish_id": bhel.id}
    )
    assert blocked_bhel.status_code == 409
    assert blocked_bhel.json()["error"]["code"] == "ALLERGEN_CONFLICT"
    assert "gluten" in blocked_bhel.json()["error"]["details"]["conflicting_allergens"]


@pytest.mark.asyncio
async def test_failed_substitution_and_invalid_quantities_preserve_cart(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers = await _eval_headers(client, diet="veg", allergens=["peanut"])
    # Add valid veg dish D0001 (Mysore Masala Dosa) at R001
    add = await client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}
    )
    assert add.status_code == 200
    orig_version = add.json()["cart_version"]

    # Invalid quantities rejected without touching cart
    for bad_qty in (0, -2, 51, 999):
        bad = await client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": "D0001", "quantity": bad_qty},
        )
        assert bad.status_code == 422

    # Attempt to substitute with a nonveg dish at R001 -> MUST FAIL & keep D0001 untouched!
    nv_r001 = (
        await db_session.execute(
            select(Dish)
            .where(Dish.restaurant_id == "R001", Dish.veg_type == "nonveg")
            .limit(1)
        )
    ).scalar_one()
    sub_fail = await client.post(
        "/api/cart/substitute",
        headers=headers,
        json={"old_dish_id": "D0001", "new_dish_id": nv_r001.id},
    )
    assert sub_fail.status_code == 409
    assert sub_fail.json()["error"]["code"] == "DIET_VIOLATION"

    view = (await client.get("/api/cart", headers=headers)).json()
    assert view["cart_version"] == orig_version
    assert [i["dish_id"] for i in view["items"]] == ["D0001"]

    # Valid safe substitution succeeds atomically & bumps version
    safe_r001 = (
        await db_session.execute(
            select(Dish)
            .where(
                Dish.restaurant_id == "R001",
                Dish.veg_type == "veg",
                Dish.id != "D0001",
                ~Dish.allergens.any("peanut"),
            )
            .limit(1)
        )
    ).scalar_one()
    sub_ok = await client.post(
        "/api/cart/substitute",
        headers=headers,
        json={"old_dish_id": "D0001", "new_dish_id": safe_r001.id, "quantity": 2},
    )
    assert sub_ok.status_code == 200
    assert sub_ok.json()["cart_version"] == orig_version + 1
    assert [(i["dish_id"], i["quantity"]) for i in sub_ok.json()["items"]] == [
        (safe_r001.id, 2)
    ]


@pytest.mark.asyncio
async def test_budget_override_never_changes_saved_profile_budget(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # D0001 costs ₹343 (34300 paise); profile budget is ₹200
    headers = await _eval_headers(client, diet="veg", budget=200)
    await client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}
    )

    prev = await client.post("/api/orders/preview", headers=headers)
    assert prev.status_code == 200
    conf_id = prev.json()["confirmation_id"]
    assert prev.json()["requires_budget_override"] is True
    assert prev.json()["policy_checks"]["budget_ok"] is False

    # Place without override authorization -> BLOCKED!
    blocked = await client.post(
        "/api/orders", headers=headers, json={"confirmation_id": conf_id}
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "BUDGET_OVERRIDE_REQUIRED"

    # Insufficient override -> BLOCKED!
    insuff = await client.post(
        "/api/orders/authorize-budget-override",
        headers=headers,
        json={
            "confirmation_id": conf_id,
            "max_authorized_paise": 30000,
            "explicit_acknowledgement": True,
        },
    )
    assert insuff.status_code == 409
    assert insuff.json()["error"]["code"] == "BUDGET_EXCEEDED"

    # Explicit one-time override for exact order amount -> SUCCEEDS!
    authz = await client.post(
        "/api/orders/authorize-budget-override",
        headers=headers,
        json={
            "confirmation_id": conf_id,
            "max_authorized_paise": 34300,
            "explicit_acknowledgement": True,
        },
    )
    assert authz.status_code == 200
    assert authz.json()["saved_profile_budget_unchanged"] is True

    placed = await client.post(
        "/api/orders", headers=headers, json={"confirmation_id": conf_id}
    )
    assert placed.status_code == 201
    assert placed.json()["budget_override_used"] is True
    assert placed.json()["total_paise"] == 34300

    # Saved profile budget MUST remain ₹200 (20000 paise)!
    prof = (await client.get("/api/me/profile", headers=headers)).json()
    assert prof["budget_paise"] == 20000


@pytest.mark.asyncio
async def test_high_value_2000_exact_boundary_and_server_ack_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Temporarily set D0001 to ₹200 (20000 paise) in test DB to test exact ₹2,000 boundary!
    d = await db_session.get(Dish, "D0001")
    orig_price = d.price_paise
    d.price_paise = 20000
    await db_session.commit()

    try:
        headers = await _eval_headers(client, diet="veg")
        # Exact ₹2,000 (10 x ₹200 = 200000 paise) -> NO big_order_ack required!
        await client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": "D0001", "quantity": 10},
        )
        p_exact = (await client.post("/api/orders/preview", headers=headers)).json()
        assert p_exact["total_paise"] == 200000
        assert p_exact["requires_big_order_ack"] is False
        ok_exact = await client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": p_exact["confirmation_id"]},
        )
        assert ok_exact.status_code == 201
        assert ok_exact.json()["big_order_ack"] is False

        # Above ₹2,000 (11 x ₹200 = 220000 paise) -> REQUIRES server-issued ack token!
        await client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": "D0001", "quantity": 11},
        )
        p_big = (await client.post("/api/orders/preview", headers=headers)).json()
        cid = p_big["confirmation_id"]
        assert p_big["total_paise"] == 220000
        assert p_big["requires_big_order_ack"] is True

        # Preview NEVER placed an order
        # Attempt with missing token or spoofed token -> BLOCKED!
        no_tok = await client.post(
            "/api/orders", headers=headers, json={"confirmation_id": cid}
        )
        assert no_tok.status_code == 409
        assert no_tok.json()["error"]["code"] == "BIG_ORDER_ACK_REQUIRED"

        fake_tok = await client.post(
            "/api/orders",
            headers=headers,
            json={
                "confirmation_id": cid,
                "big_order_ack_token": "hva_fake_spoofed_token_123456",
            },
        )
        assert fake_tok.status_code == 409
        assert fake_tok.json()["error"]["code"] == "BIG_ORDER_ACK_REQUIRED"

        # Server-validated acknowledgement succeeds!
        ack = await client.post(
            "/api/orders/acknowledge-high-value",
            headers=headers,
            json={"confirmation_id": cid, "explicit_acknowledgement": True},
        )
        assert ack.status_code == 200
        ack_token = ack.json()["big_order_ack_token"]

        placed = await client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": cid, "big_order_ack_token": ack_token},
        )
        assert placed.status_code == 201
        assert placed.json()["big_order_ack"] is True
        assert placed.json()["total_paise"] == 220000
    finally:
        d = await db_session.get(Dish, "D0001")
        d.price_paise = orig_price
        await db_session.commit()


@pytest.mark.asyncio
async def test_confirmation_invalidation_replay_theft_expiry_and_price_change(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers_a = await _eval_headers(client, diet="veg")
    headers_b = await _eval_headers(client, diet="veg")
    await client.post("/api/cart/items", headers=headers_a, json={"dish_id": "D0001"})

    # 1. Cross-user confirmation theft blocked
    cid1 = (await client.post("/api/orders/preview", headers=headers_a)).json()[
        "confirmation_id"
    ]
    theft = await client.post(
        "/api/orders", headers=headers_b, json={"confirmation_id": cid1}
    )
    assert theft.status_code == 404
    assert theft.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # 2. Modification after preview invalidates cid1
    await client.patch("/api/cart/items/D0001", headers=headers_a, json={"quantity": 2})
    stale = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid1}
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "CONFIRMATION_SUPERSEDED"

    # 3. Address change after preview invalidates confirmation
    cid2 = (await client.post("/api/orders/preview", headers=headers_a)).json()[
        "confirmation_id"
    ]
    addr_id = (await client.get("/api/me/addresses", headers=headers_a)).json()[0]["id"]
    await client.put(
        f"/api/me/addresses/{addr_id}",
        headers=headers_a,
        json={"address_line": "New Street 99"},
    )
    addr_stale = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid2}
    )
    assert addr_stale.status_code == 409

    # 4. Profile change after preview invalidates confirmation
    cid3 = (await client.post("/api/orders/preview", headers=headers_a)).json()[
        "confirmation_id"
    ]
    await client.put(
        "/api/me/profile", headers=headers_a, json={"allergens": ["dairy"]}
    )
    prof_stale = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid3}
    )
    assert prof_stale.status_code == 409

    # 5. Expired confirmation rejected
    cid4 = (await client.post("/api/orders/preview", headers=headers_a)).json()[
        "confirmation_id"
    ]
    await db_session.execute(
        update(OrderConfirmation)
        .where(OrderConfirmation.confirmation_token == cid4)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
    )
    await db_session.commit()
    exp_res = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid4}
    )
    assert exp_res.status_code == 409
    assert exp_res.json()["error"]["code"] == "CONFIRMATION_EXPIRED"

    # 6. Restaurant closure after preview rejected (token NOT consumed!)
    cid5 = (await client.post("/api/orders/preview", headers=headers_a)).json()[
        "confirmation_id"
    ]
    rest = await db_session.get(Restaurant, "R001")
    rest.is_open = False
    await db_session.commit()
    try:
        closed_res = await client.post(
            "/api/orders", headers=headers_a, json={"confirmation_id": cid5}
        )
        assert closed_res.status_code == 409
        assert closed_res.json()["error"]["code"] == "RESTAURANT_CLOSED"
    finally:
        rest = await db_session.get(Restaurant, "R001")
        rest.is_open = True
        await db_session.commit()

    # 7. Authoritative price change after preview rejected
    dish = await db_session.get(Dish, "D0001")
    orig_price = dish.price_paise
    dish.price_paise = orig_price + 5000
    await db_session.commit()
    try:
        price_res = await client.post(
            "/api/orders", headers=headers_a, json={"confirmation_id": cid5}
        )
        assert price_res.status_code == 409
        assert price_res.json()["error"]["code"] == "PRICE_CHANGED"
    finally:
        dish = await db_session.get(Dish, "D0001")
        dish.price_paise = orig_price
        await db_session.commit()

    # 8. Valid preview -> place -> replay rejected!
    cid6 = (await client.post("/api/orders/preview", headers=headers_a)).json()[
        "confirmation_id"
    ]
    ok = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid6}
    )
    assert ok.status_code == 201
    replay = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid6}
    )
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "CONFIRMATION_ALREADY_USED"

    # Exactly 1 order persisted
    total_orders = await db_session.scalar(select(func.count()).select_from(Order))
    assert total_orders == 1

    # Sanity check: profile budget never altered implicitly
    prof_db = (await db_session.execute(select(UserProfile).limit(1))).scalar_one()
    assert prof_db.budget_paise is None
