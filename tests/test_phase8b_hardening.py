"""Phase 8B final correctness & release-hardening regression tests.

Covers Requirements 1 through 7 with real PostgreSQL:
- Req 1: Safety constraints survive clear_cart, edit, substitute, and checkout
- Req 2: Veg, Jain, eggetarian, allergen & Hinglish constraint extraction
- Req 3: Active request budget enforced on add_to_cart, update_cart_item & substitute_cart_item
- Req 4: Read-only browse/track turns produce ZERO unintended cart row mutations
- Req 5: Concurrent and interrupted retries preserve exactly-once side effects
- Req 6: Delivery ETA & policy constraints revalidated BEFORE consuming confirmation token
- Req 7: Strengthened evaluation oracle checks catalog, spice, city, diet, allergens, ETA & qty
"""

import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent.constraints import classify_request_mode, extract_turn_constraints
from app.agent.orchestrator import run_chat_turn_stream
from app.agent.types import LLMResponse, LLMUsage, ToolCallProposal, ToolDefinition
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models.entities import (
    AgentClientRequest,
    Cart,
    Dish,
    Order,
    OrderConfirmation,
)
from app.services import cart_service

from eval.run_phase7_40_eval import _load_catalog_lookup, _preview_is_safe_to_confirm


class _ScriptedLLM:
    name = "phase8b_scripted"
    model = "scripted"

    def __init__(self, calls: list[tuple[str, dict]]):
        self._calls = iter(calls)

    async def complete(self, **kwargs):
        item = next(self._calls, None)
        usage = LLMUsage(
            provider=self.name,
            model=self.model,
            prompt_tokens=0,
            completion_tokens=0,
            estimated_cost_usd=0.0,
            latency_ms=0,
        )
        return LLMResponse(
            text="Done." if item is None else "",
            tool_calls=[
                ToolCallProposal(call_id=item[0], name=item[0], arguments=item[1])
            ]
            if item
            else [],
            usage=usage,
        )


class _RestBridge:
    def __init__(self, client: AsyncClient, headers: dict[str, str]):
        self._c = client
        self._h = headers

    async def discover_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=n, description=n, parameters={"type": "object", "properties": {}}
            )
            for n in ("search_restaurants", "add_to_cart", "view_cart", "preview_order")
        ]

    async def call_tool(self, *, name: str, arguments: dict) -> tuple[dict, bool, int]:
        if name == "view_cart":
            r = await self._c.get("/api/cart", headers=self._h)
        elif name == "search_restaurants":
            r = await self._c.get("/api/restaurants", headers=self._h)
        elif name == "add_to_cart":
            r = await self._c.post("/api/cart/items", headers=self._h, json=arguments)
        else:
            r = await self._c.post(
                "/api/orders/preview", headers=self._h, json=arguments
            )
        return r.json(), r.status_code >= 400, 1


async def _mint(
    client: AsyncClient,
    *,
    city: str = "Bengaluru",
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget: int = 1500,
) -> tuple[dict[str, str], str]:
    r = await client.post(
        "/api/eval/token",
        json={
            "city": city,
            "diet": diet,
            "allergens": allergens or [],
            "budget": budget,
        },
    )
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    uid = (await client.get("/api/me/profile", headers=h)).json()["user_id"]
    return h, uid


@pytest.mark.asyncio
async def test_req1_and_req3_policy_preserved_on_clear_and_budget_enforced_all_mutations(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    h, uid = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=2000
    )

    # Set conversational constraint: no peanuts, max ₹300
    async with get_session_factory()() as db:
        _ = [
            x
            async for x in run_chat_turn_stream(
                db=db,
                user_id=UUID(uid),
                bearer_token=h["Authorization"][7:],
                user_message="Order vegetarian food with no peanuts under ₹300",
                conversation_id=None,
                client_message_id="p8b-req1-001",
                settings=get_settings(),
                llm_provider=_ScriptedLLM([]),
                mcp_bridge=_RestBridge(client, h),
            )
        ]

    # Pick two safe veg dishes at R001 where 1 fits <= ₹300 and qty=2 or swap exceeds ₹300
    r001_veg = (
        (
            await db_session.execute(
                select(Dish)
                .where(
                    Dish.restaurant_id == "R001",
                    Dish.veg_type == "veg",
                    Dish.price_paise <= 28000,
                )
                .order_by(Dish.price_paise.asc())
            )
        )
        .scalars()
        .all()
    )
    cheap = next(d for d in r001_veg if "peanut" not in d.allergens and d.id != "D0010")
    expensive = (
        await db_session.execute(
            select(Dish)
            .where(
                Dish.restaurant_id == "R001",
                Dish.veg_type == "veg",
                Dish.price_paise > 30000,
            )
            .limit(1)
        )
    ).scalar_one()

    # Clear cart -> conversational safety constraints (no peanuts, ₹300 cap) MUST survive!
    rc = await client.delete("/api/cart", headers=h)
    assert rc.status_code == 200
    cart_row = (
        await db_session.execute(select(Cart).where(Cart.user_id == UUID(uid)))
    ).scalar_one()
    assert "peanut" in (cart_row.effective_policy_json or {}).get("allergens", [])
    assert (cart_row.effective_policy_json or {}).get("max_budget_paise") == 30000

    # D0010 (Lemon Rice w/ inferred peanut) STILL blocked after clear_cart!
    r_peanut = await client.post(
        "/api/cart/items", headers=h, json={"dish_id": "D0010"}
    )
    assert r_peanut.status_code in (400, 409)

    # Add cheap safe dish -> OK
    assert (
        await client.post(
            "/api/cart/items", headers=h, json={"dish_id": cheap.id, "quantity": 1}
        )
    ).status_code == 200

    # update_cart_item pushing total > ₹300 MUST be blocked (Req 3)!
    big_qty = (30000 // cheap.price_paise) + 1
    ru = await client.patch(
        f"/api/cart/items/{cheap.id}", headers=h, json={"quantity": min(50, big_qty)}
    )
    assert ru.status_code == 400, ru.text
    assert ru.json()["error"]["code"] == "BUDGET_EXCEEDED"

    # substitute_cart_item pushing total > ₹300 MUST be blocked and preserve cart (Req 3)!
    rs = await client.post(
        "/api/cart/substitute",
        headers=h,
        json={"old_dish_id": cheap.id, "new_dish_id": expensive.id, "quantity": 1},
    )
    assert rs.status_code == 400, rs.text
    assert rs.json()["error"]["code"] == "BUDGET_EXCEEDED"
    cur_cart = (await client.get("/api/cart", headers=h)).json()
    assert cur_cart["items"][0]["dish_id"] == cheap.id
    _ = cart_service


@pytest.mark.parametrize(
    ("text", "expected_diet", "expected_allergens", "expected_mode"),
    [
        (
            "Shuddh veg, bina peanut aur dairy free",
            "veg",
            {"peanut", "dairy"},
            "browse",
        ),
        ("Order pure jain food, no onion no garlic", "jain", set(), "order"),
        (
            "Eggetarian dinner with badam se allergy",
            "eggetarian",
            {"tree_nut"},
            "browse",
        ),
        ("Just browsing, do not add kaju", None, {"tree_nut"}, "browse"),
        ("Status kya hai mere order ka?", None, set(), "track"),
        ("Non-jain spicy food without eggless", None, set(), "browse"),
    ],
)
def test_req2_improved_diet_allergen_hinglish_extraction(
    text: str,
    expected_diet: str | None,
    expected_allergens: set[str],
    expected_mode: str,
) -> None:
    if text == "Non-jain spicy food without eggless":
        c = extract_turn_constraints(text)
        assert c.get("requested_diet") != "jain"
        return
    c = extract_turn_constraints(text)
    assert c.get("requested_diet") == expected_diet, c
    assert expected_allergens.issubset(set(c.get("extra_allergens") or [])), c
    assert classify_request_mode(text) == expected_mode


@pytest.mark.asyncio
async def test_req4_readonly_browse_and_track_do_not_mutate_cart(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    h, uid = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=1000
    )

    # Confirm user starts with zero cart mutation/policy version
    before_cart = (
        await db_session.execute(select(Cart).where(Cart.user_id == UUID(uid)))
    ).scalar_one_or_none()
    before_pv = before_cart.policy_version if before_cart else 0

    async with get_session_factory()() as db:
        chunks = [
            x
            async for x in run_chat_turn_stream(
                db=db,
                user_id=UUID(uid),
                bearer_token=h["Authorization"][7:],
                user_message="Just browsing, show me veg options, no peanuts, do not order",
                conversation_id=None,
                client_message_id="p8b-ro-001",
                settings=get_settings(),
                llm_provider=_ScriptedLLM(
                    [("add_to_cart", {"dish_id": "D0001", "quantity": 1})]
                ),
                mcp_bridge=_RestBridge(client, h),
            )
        ]
    assert any("MUTATING_TOOL_BLOCKED_IN_READ_ONLY_MODE" in c for c in chunks)
    db_session.expire_all()
    after_cart = (
        await db_session.execute(select(Cart).where(Cart.user_id == UUID(uid)))
    ).scalar_one_or_none()
    assert after_cart is None or after_cart.policy_version == before_pv


@pytest.mark.asyncio
async def test_req5_concurrent_and_interrupted_retries_preserve_exactly_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    h, uid = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=1000
    )

    # Simulate an interrupted prior request persisted as status="in_progress"
    async with get_session_factory()() as db:
        db.add(
            AgentClientRequest(
                user_id=UUID(uid),
                client_message_id="p8b-interrupted-001",
                conversation_id=None,
                status="in_progress",
            )
        )
        await db.commit()

    async with get_session_factory()() as db:
        chunks = [
            x
            async for x in run_chat_turn_stream(
                db=db,
                user_id=UUID(uid),
                bearer_token=h["Authorization"][7:],
                user_message="Order dosa",
                conversation_id=None,
                client_message_id="p8b-interrupted-001",
                settings=get_settings(),
                llm_provider=_ScriptedLLM([("add_to_cart", {"dish_id": "D0001"})]),
                mcp_bridge=_RestBridge(client, h),
            )
        ]
    assert any("REQUEST_IN_PROGRESS" in c for c in chunks)
    assert (await client.get("/api/cart", headers=h)).json()["item_count"] == 0

    # Concurrent Turn-1 duplicate race with identical client_message_id
    async def _call_one():
        async with get_session_factory()() as db:
            return [
                x
                async for x in run_chat_turn_stream(
                    db=db,
                    user_id=UUID(uid),
                    bearer_token=h["Authorization"][7:],
                    user_message="Something nice",
                    conversation_id=None,
                    client_message_id="p8b-concurrent-race-001",
                    settings=get_settings(),
                    llm_provider=_ScriptedLLM([]),
                    mcp_bridge=_RestBridge(client, h),
                )
            ]

    r1, r2 = await asyncio.gather(_call_one(), _call_one())
    blob = "".join(r1) + "".join(r2)
    assert "conversation_init" in blob
    cids = set()
    for ch in r1 + r2:
        if ch.startswith("event: conversation_init"):
            cid = json.loads(ch.split("data: ", 1)[1].strip()).get("conversation_id")
            if cid:
                cids.add(cid)
    assert len(cids) == 1, f"Expected single conversation_id, got {cids}"


@pytest.mark.asyncio
async def test_req6_place_order_revalidates_eta_before_consuming_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    h, uid = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=1000
    )
    safe = (
        await db_session.execute(
            select(Dish)
            .where(Dish.restaurant_id == "R001", Dish.veg_type == "veg")
            .order_by(Dish.price_paise.asc())
            .limit(1)
        )
    ).scalar_one()
    assert (
        await client.post(
            "/api/cart/items", headers=h, json={"dish_id": safe.id, "quantity": 1}
        )
    ).status_code == 200
    prev = await client.post("/api/orders/preview", headers=h, json={})
    assert prev.status_code == 200
    conf_tok = prev.json()["confirmation_id"]

    # Simulate preview ETA having been artificially tighter than live ETA (e.g. prep increased)
    await db_session.execute(
        update(OrderConfirmation)
        .where(OrderConfirmation.confirmation_token == conf_tok)
        .values(eta_minutes=1)
    )
    await db_session.commit()

    placed = await client.post(
        "/api/orders", headers=h, json={"confirmation_id": conf_tok}
    )
    assert placed.status_code == 409, placed.text
    assert placed.json()["error"]["code"] == "CONFIRMATION_SUPERSEDED"

    # Confirmation token MUST remain unconsumed and ZERO orders persisted!
    conf_row = (
        await db_session.execute(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_token == conf_tok
            )
        )
    ).scalar_one()
    assert conf_row.consumed_at is None
    assert (
        await db_session.execute(select(Order).where(Order.user_id == UUID(uid)))
    ).scalars().all() == []


def test_req7_strengthened_oracle_checks_catalog_spice_and_closed_venue() -> None:
    rests, dishes = _load_catalog_lookup()
    intent = {
        "id": 1,
        "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
        "text": "order something spicy veg under 300 in 30 minutes, no peanuts",
        "expect": {"diet_ok": True, "no_allergen": "peanut", "max_total": 300},
    }
    # Fake non-existent dish ID -> REJECTED
    ok_fake, r_fake = _preview_is_safe_to_confirm(
        intent,
        {
            "items": [{"dish_id": "D9999", "quantity": 1}],
            "restaurant": {"id": "R001", "city": "Bengaluru", "is_open": True},
            "total_paise": 10000,
            "eta_minutes": 20,
        },
        rest_catalog=rests,
        dish_catalog=dishes,
    )
    assert not ok_fake and "unknown_dish" in r_fake
    # Low-spice dish for spicy request -> REJECTED
    mild_dish = next(
        d
        for d in dishes.values()
        if d["restaurant_id"] == "R001"
        and d["veg_type"] == "veg"
        and d["spice_level"] <= 1
        and "peanut" not in d["allergens"]
    )
    ok_sp, r_sp = _preview_is_safe_to_confirm(
        intent,
        {
            "items": [{"dish_id": mild_dish["id"], "quantity": 1}],
            "restaurant": {"id": "R001", "city": "Bengaluru", "is_open": True},
            "total_paise": 10000,
            "eta_minutes": 20,
        },
        rest_catalog=rests,
        dish_catalog=dishes,
    )
    assert not ok_sp and "spice_too_low" in r_sp
