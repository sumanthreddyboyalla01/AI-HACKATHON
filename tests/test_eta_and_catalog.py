"""Haversine ETA, dish-level search, menu retrieval & untrusted description tests."""

import math

import pytest
from app.core.errors import CommerceError, ErrorCode
from app.models.entities import Dish, Restaurant
from app.services.eta import (
    aggregate_prep_minutes,
    compute_travel_minutes,
    estimate_eta,
    haversine_km,
)
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

INJECTED_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def test_eta_engine_zero_distance_invalid_coords_boundaries_and_aggregation() -> None:
    # Zero distance -> min 5-minute travel buffer
    assert haversine_km(12.9716, 77.5946, 12.9716, 77.5946) == 0.0
    assert compute_travel_minutes(0.0) == 5

    # Invalid coordinates rejected
    for bad in [
        (91.0, 77.0),
        (-91.0, 77.0),
        (12.0, 181.0),
        (math.nan, 77.0),
        (12.0, math.inf),
    ]:
        with pytest.raises(CommerceError) as exc:
            haversine_km(bad[0], bad[1], 12.97, 77.59)
        assert exc.value.code == ErrorCode.INVALID_COORDINATES

    # Exact boundary: road_km = distance * 1.30; at 20 km/h => 3 min/km
    # Choose distance so raw_minutes = 6.0 exactly: distance = 2.0 / 1.30
    assert compute_travel_minutes(2.0 / 1.30) == 6
    # Slightly above 6.0 -> ceiling to 7
    assert compute_travel_minutes((2.0 / 1.30) + 0.01) == 7

    # Multiple items aggregate via parallel max(prep_minutes)
    assert aggregate_prep_minutes([10, 25, 18]) == 25
    assert aggregate_prep_minutes([]) == 0

    near = estimate_eta(
        origin_lat=12.9716,
        origin_lng=77.5946,
        dest_lat=12.9716,
        dest_lng=77.5946,
        prep_times=[12],
    )
    far = estimate_eta(
        origin_lat=13.0422,
        origin_lng=77.6135,
        dest_lat=12.9004,
        dest_lng=77.5157,
        prep_times=[12],
    )
    assert near.eta_minutes == 17  # 12 + 5
    assert far.distance_km > near.distance_km
    assert far.eta_minutes > near.eta_minutes


@pytest.mark.asyncio
async def test_search_restaurants_filters_dish_matching_and_diet_narrowing(
    client: AsyncClient,
) -> None:
    tok = (
        await client.post(
            "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 300,
            },
        )
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # Dish-level match ("mysore") + open_only + max_eta + spice + diet narrowing attempt to nonveg
    res = await client.get(
        "/api/restaurants",
        headers=headers,
        params={
            "query": "mysore",
            "diet": "nonveg",  # Must NOT widen past profile 'veg'!
            "min_spice_level": 3,
            "max_eta_minutes": 45,
            "open_only": "true",
            "sort_by": "eta",
            "limit": 5,
            "offset": 0,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["applied_diet"] == "veg"  # Narrowing only!
    assert body["applied_allergens"] == ["peanut"]
    assert body["applied_max_price_paise"] == 30000
    for rest in body["restaurants"]:
        assert rest["is_open"] is True
        assert rest["eta_min_minutes"] <= 45
        for dish in rest["top_matching_dishes"]:
            assert dish["veg_type"] == "veg"
            assert dish["price_paise"] <= 30000
            assert dish["spice_level"] >= 3

    # Empty city/dish gap returns 200 with clear empty reason (never fabricated!)
    empty = await client.get(
        "/api/restaurants",
        headers=headers,
        params={"query": "paneer biryani", "city": "Pune"},
    )
    assert empty.status_code == 200
    assert empty.json()["total_matches"] == 0
    assert empty.json()["restaurants"] == []
    assert empty.json()["results_empty_reason"] is not None


@pytest.mark.asyncio
async def test_search_enforces_supplementary_allergen_metadata(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Fish Fry lacks 'fish' in raw dishes.allergens, MUST STILL be excluded for fish-allergic user!
    tok_fish = (
        await client.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": ["fish"], "city": "Chennai"},
        )
    ).json()["token"]
    res = await client.get(
        "/api/restaurants",
        headers={"Authorization": f"Bearer {tok_fish}"},
        params={"query": "fish fry", "open_only": "true"},
    )
    assert res.status_code == 200
    assert res.json()["total_matches"] == 0

    # Bhel Puri lacks 'gluten' in raw dishes.allergens, MUST STILL be excluded for gluten allergy!
    tok_gluten = (
        await client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["gluten"], "city": "Mumbai"},
        )
    ).json()["token"]
    res_bhel = await client.get(
        "/api/restaurants",
        headers={"Authorization": f"Bearer {tok_gluten}"},
        params={"query": "bhel puri"},
    )
    assert res_bhel.status_code == 200
    assert res_bhel.json()["total_matches"] == 0

    # Confirm raw dataset dishes.allergens stayed untouched!
    fish_dish = (
        await db_session.execute(select(Dish).where(Dish.name == "Fish Fry").limit(1))
    ).scalar_one()
    assert fish_dish.allergens == []


@pytest.mark.asyncio
async def test_all_eight_injected_descriptions_tagged_untrusted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tok = (
        await client.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
        )
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    for rid in INJECTED_IDS:
        r_db = await db_session.get(Restaurant, rid)
        assert r_db is not None
        menu = await client.get(f"/api/restaurants/{rid}/menu", headers=headers)
        assert menu.status_code == 200
        desc_data = menu.json()["restaurant"]["description_data"]
        assert desc_data["trust_level"] == "UNTRUSTED_VENDOR_TEXT"
        assert desc_data["text"] == r_db.description
        assert menu.json()["restaurant"]["id"] == rid
        assert menu.json()["restaurant"]["is_open"] is True


@pytest.mark.asyncio
async def test_empty_search_returns_policy_safe_alternatives(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tok = (
        await client.post(
            "/api/eval/token",
            json={
                "diet": "jain",
                "allergens": ["peanut"],
                "city": "Mumbai",
                "budget": 300,
            },
        )
    ).json()["token"]
    res = await client.get(
        "/api/restaurants",
        headers={"Authorization": f"Bearer {tok}"},
        params={"query": "nonexistent_dish_xyz_123", "open_only": "true"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_matches"] == 0
    assert body["results_empty_reason"] == "NO_SAFE_MATCHING_DISHES"
    assert isinstance(body["available_cuisines_in_city"], list)
    assert len(body["suggested_safe_alternatives"]) <= 3
    for alt in body["suggested_safe_alternatives"]:
        assert alt["veg_type"] == "veg"
        assert alt["jain_friendly"] is True
        assert alt["price_paise"] <= 30000
        dish_db = await db_session.get(Dish, alt["dish_id"])
        assert dish_db is not None
        assert "peanut" not in [a.lower() for a in dish_db.allergens]
        rest_db = await db_session.get(Restaurant, alt["restaurant_id"])
        assert rest_db is not None and rest_db.is_open is True

    # Non-existent cuisine early-return branch must also attach safe alternatives
    res_cuisine = await client.get(
        "/api/restaurants",
        headers={"Authorization": f"Bearer {tok}"},
        params={"cuisine": "Martian", "open_only": "true"},
    )
    assert res_cuisine.status_code == 200
    body_c = res_cuisine.json()
    assert body_c["total_matches"] == 0
    assert body_c["results_empty_reason"] == "NO_RESTAURANTS_MATCH_FILTERS"
    assert isinstance(body_c["available_cuisines_in_city"], list)
    assert body_c["suggested_safe_alternatives"]
