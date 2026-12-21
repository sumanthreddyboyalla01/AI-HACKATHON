"""Profile management, allergen normalization, cross-user isolation, and eval token tests."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.policies import DietType, normalize_allergens
from app.models.entities import (
    Cart,
    OrderConfirmation,
    User,
    UserAddress,
)
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
@pytest.mark.parametrize("diet", [d.value for d in DietType])
async def test_eval_token_supports_all_four_diets_and_works_with_auth(
    client: AsyncClient, diet: str
) -> None:
    res = await client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": ["peanuts", "soya"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    assert isinstance(token, str) and len(token) > 40

    prof = await client.get(
        "/api/me/profile", headers={"Authorization": f"Bearer {token}"}
    )
    assert prof.status_code == 200
    body = prof.json()
    assert body["diet"] == diet
    assert body["allergens"] == ["peanut", "soy"]
    assert body["city"] == "Bengaluru"
    assert body["budget_paise"] == 50000
    assert body["is_eval_user"] is True


@pytest.mark.asyncio
async def test_eval_token_rejects_malformed_and_invalid_inputs(
    client: AsyncClient,
) -> None:
    bad_payloads = [
        {"diet": "carnivore", "allergens": [], "city": "Bengaluru"},
        {"diet": "veg", "allergens": ["unicorn_dust"], "city": "Bengaluru"},
        {"diet": "veg", "allergens": [], "city": "Atlantis"},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": -100},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 0},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "is_admin": True},
        {"allergens": [], "city": "Bengaluru"},
    ]
    for payload in bad_payloads:
        res = await client.post("/api/eval/token", json=payload)
        assert res.status_code == 422, (
            f"Expected 422 for {payload}, got {res.status_code}"
        )


@pytest.mark.asyncio
async def test_concurrent_eval_token_requests_create_fresh_isolated_users(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    async def _request_one(i: int) -> str:
        res = await client.post(
            "/api/eval/token",
            json={
                "diet": ["veg", "jain", "eggetarian", "nonveg"][i % 4],
                "allergens": ["peanut"] if i % 2 == 0 else [],
                "city": ["Bengaluru", "Mumbai", "Delhi", "Pune"][i % 4],
                "budget": 400 + i * 10,
            },
        )
        assert res.status_code == 200, res.text
        return res.json()["token"]

    tokens = await asyncio.gather(*[_request_one(i) for i in range(12)])
    assert len(set(tokens)) == 12

    profiles = await asyncio.gather(
        *[
            client.get("/api/me/profile", headers={"Authorization": f"Bearer {tok}"})
            for tok in tokens
        ]
    )
    user_ids = {p.json()["user_id"] for p in profiles}
    assert len(user_ids) == 12

    users_count = await db_session.scalar(select(func.count()).select_from(User))
    carts_count = await db_session.scalar(select(func.count()).select_from(Cart))
    addrs_count = await db_session.scalar(select(func.count()).select_from(UserAddress))
    assert users_count == 12
    assert carts_count == 12
    assert addrs_count == 12


@pytest.mark.asyncio
async def test_cross_user_profile_and_address_isolation(client: AsyncClient) -> None:
    tok_a = (
        await client.post(
            "/api/eval/token",
            json={
                "diet": "jain",
                "allergens": ["dairy"],
                "city": "Mumbai",
                "budget": 350,
            },
        )
    ).json()["token"]
    tok_b = (
        await client.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": [], "city": "Delhi", "budget": 900},
        )
    ).json()["token"]

    # User A creates a private address
    addr_a = await client.post(
        "/api/me/addresses",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={
            "label": "Home",
            "address_line": "101 Marine Drive",
            "city": "Mumbai",
            "lat": 19.076,
            "lng": 72.8777,
            "is_default": True,
        },
    )
    assert addr_a.status_code == 201
    addr_a_id = addr_a.json()["id"]

    # User B cannot see, update, or delete User A's address
    list_b = await client.get(
        "/api/me/addresses", headers={"Authorization": f"Bearer {tok_b}"}
    )
    assert addr_a_id not in [a["id"] for a in list_b.json()]

    upd_b = await client.put(
        f"/api/me/addresses/{addr_a_id}",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"label": "Hijacked"},
    )
    assert upd_b.status_code == 404

    del_b = await client.delete(
        f"/api/me/addresses/{addr_a_id}",
        headers={"Authorization": f"Bearer {tok_b}"},
    )
    assert del_b.status_code == 404

    # User A profile remains untouched
    prof_a = await client.get(
        "/api/me/profile", headers={"Authorization": f"Bearer {tok_a}"}
    )
    assert prof_a.json()["diet"] == "jain"
    assert prof_a.json()["allergens"] == ["dairy"]


@pytest.mark.asyncio
async def test_profile_update_validation_and_coordinate_bounds(
    client: AsyncClient,
) -> None:
    tok = (
        await client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Pune"},
        )
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # Valid update with allergen aliases
    upd = await client.put(
        "/api/me/profile",
        headers=headers,
        json={
            "diet": "jain",
            "allergens": ["kaju", "badam", "groundnuts", "prawns"],
            "budget": 600,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["diet"] == "jain"
    assert upd.json()["allergens"] == ["peanut", "shellfish", "tree_nut"]
    assert upd.json()["budget_paise"] == 60000

    # Invalid negative budget & unknown field (mass assignment attempt)
    assert (
        await client.put("/api/me/profile", headers=headers, json={"budget": -50})
    ).status_code == 422
    assert (
        await client.put(
            "/api/me/profile", headers=headers, json={"is_eval_user": False}
        )
    ).status_code == 422

    # Invalid coordinates rejected
    bad_addr = await client.post(
        "/api/me/addresses",
        headers=headers,
        json={
            "label": "Bad",
            "address_line": "Nowhere",
            "city": "Pune",
            "lat": 99.0,
            "lng": 73.85,
        },
    )
    assert bad_addr.status_code == 422


@pytest.mark.asyncio
async def test_profile_safety_change_invalidates_open_confirmations(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tok = (
        await client.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
        )
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}
    prof = (await client.get("/api/me/profile", headers=headers)).json()
    uid = prof["user_id"]

    cart = (
        await db_session.execute(select(Cart).where(Cart.user_id == uid))
    ).scalar_one()
    addr = (
        await db_session.execute(select(UserAddress).where(UserAddress.user_id == uid))
    ).scalar_one()
    conf = OrderConfirmation(
        confirmation_token="conf_test_invalidation_token_123456",
        user_id=uid,
        cart_id=cart.id,
        cart_version=1,
        restaurant_id="R001",
        address_id=addr.id,
        cart_hash="a" * 64,
        items_snapshot=[{"dish_id": "D0001", "qty": 1, "unit_price_paise": 34300}],
        subtotal_paise=34300,
        total_paise=34300,
        eta_minutes=20,
        requires_big_order_ack=False,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    db_session.add(conf)
    await db_session.commit()

    # Changing allergens must invalidate the pending confirmation
    upd = await client.put(
        "/api/me/profile", headers=headers, json={"allergens": ["peanut"]}
    )
    assert upd.status_code == 200
    await db_session.refresh(conf)
    assert conf.invalidated_at is not None
    assert conf.invalidation_reason == "PROFILE_UPDATED"


def test_allergen_alias_normalization() -> None:
    assert normalize_allergens(["Peanuts", "moongfali", "groundnut"]) == ["peanut"]
    assert normalize_allergens(["milk", "lactose", "paneer", "Ghee"]) == ["dairy"]
    assert normalize_allergens(["wheat", "maida"]) == ["gluten"]
    assert normalize_allergens(["prawns", "shrimp", "CRAB"]) == ["shellfish"]
    assert normalize_allergens(["soya", "tofu", "soy_sauce"]) == ["soy"]
    assert normalize_allergens(["cashew", "badam", "pista", "tree nuts"]) == [
        "tree_nut"
    ]
    assert normalize_allergens(["anda", "eggs"]) == ["egg"]
    with pytest.raises(ValueError, match="Unknown allergen"):
        normalize_allergens(["kryptonite"])
