"""Real Streamable HTTP MCP integration & adversarial test suite (official MCP Python SDK).

Spins up a real Uvicorn server on an ephemeral localhost port backed by TEST_DATABASE_URL,
then drives `http://127.0.0.1:<port>/mcp` (NO trailing slash!) via the official
`mcp.client.streamable_http.streamablehttp_client` and `ClientSession`.
"""

import asyncio
import json
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt
import pytest
from app.core.config import get_settings
from app.core.security import create_jwt
from app.models.entities import Dish, Order, OrderConfirmation, Restaurant, User
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

MANDATORY_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
SUPPORTING_TOOLS = {
    "update_cart_item",
    "remove_from_cart",
    "clear_cart",
    "substitute_cart_item",
    "authorize_budget_override",
    "acknowledge_high_value",
    "get_user_profile",
}
FORBIDDEN_MODEL_ARGS = {
    "user_id",
    "owner_id",
    "is_admin",
    "admin",
    "trust_level",
    "preapproved",
    "bypass_policy",
    "override_diet",
    "override_allergens",
}
CLOSED_IDS = ("R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117")
INJECTED_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def mcp_server_url() -> Iterator[str]:
    """Run real Uvicorn subprocess serving FastAPI + official FastMCP /mcp on localhost."""
    port = _find_free_port()
    repo_root = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--app-dir",
            str(repo_root / "backend"),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(repo_root),
    )

    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base}/health/live", timeout=1.0)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.terminate()
        raise RuntimeError("Uvicorn MCP subprocess failed to start in time.")

    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()


@asynccontextmanager
async def _open_mcp_session(base_url: str, token: str) -> AsyncIterator[ClientSession]:
    async with (
        streamablehttp_client(
            f"{base_url}/mcp",
            headers={"Authorization": f"Bearer {token}"},
        ) as (read_stream, write_stream, _),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        yield session


async def _get_eval_token(
    base_url: str,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> str:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as c:
        res = await c.post("/api/eval/token", json=payload)
        assert res.status_code == 200, res.text
        return res.json()["token"]


def _parse_tool_data(result) -> dict:
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


@pytest.mark.asyncio
async def test_mcp_exact_path_no_redirect_and_auth_rejections(
    mcp_server_url: str, db_session: AsyncSession
) -> None:
    mcp_url = f"{mcp_server_url}/mcp"
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "auth-probe", "version": "1.0"},
        },
    }
    async with httpx.AsyncClient(follow_redirects=False, timeout=10.0) as c:
        # 1. Missing token -> 401 (NOT 307 redirect!)
        r_missing = await c.post(mcp_url, json=init_body)
        assert r_missing.status_code == 401
        assert r_missing.json()["error"]["code"] == "AUTH_REQUIRED"

        # 2. Malformed scheme -> 401
        r_mal = await c.post(
            mcp_url, json=init_body, headers={"Authorization": "Basic abc"}
        )
        assert r_mal.status_code == 401
        assert r_mal.json()["error"]["code"] == "INVALID_TOKEN"

        # 3. Garbage token -> 401
        r_bad = await c.post(
            mcp_url, json=init_body, headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert r_bad.status_code == 401
        assert r_bad.json()["error"]["code"] == "INVALID_TOKEN"

        # 4. Unsigned alg:none JWT -> 401
        tok = await _get_eval_token(mcp_server_url)
        user_id = (
            await db_session.execute(
                select(User.id).where(User.is_eval_user.is_(True)).limit(1)
            )
        ).scalar_one()
        none_jwt = jwt.encode(
            {
                "sub": str(user_id),
                "jti": "fake",
                "typ": "eval",
                "iat": 1,
                "exp": 9999999999,
            },
            key="",
            algorithm="none",
        )
        r_none = await c.post(
            mcp_url, json=init_body, headers={"Authorization": f"Bearer {none_jwt}"}
        )
        assert r_none.status_code == 401

        # 5. Tampered signature -> 401
        parts = tok.split(".")
        tampered = f"{parts[0]}.{parts[1]}.{'X' * len(parts[2])}"
        r_tamp = await c.post(
            mcp_url, json=init_body, headers={"Authorization": f"Bearer {tampered}"}
        )
        assert r_tamp.status_code == 401

        # 6. Expired JWT -> 401
        exp_jwt, _, _ = create_jwt(
            settings=get_settings(),
            user_id=user_id,
            token_type="eval",
            expires_delta=timedelta(seconds=-10),
        )
        r_exp = await c.post(
            mcp_url, json=init_body, headers={"Authorization": f"Bearer {exp_jwt}"}
        )
        assert r_exp.status_code == 401

        # 7. Wrong token type (refresh token) -> 401
        su = await c.post(
            f"{mcp_server_url}/api/auth/signup",
            json={
                "email": "mcpref@example.com",
                "password": "StrongPassword123",
                "full_name": "Ref Check",
                "diet": "veg",
                "allergens": [],
                "city": "Bengaluru",
            },
        )
        refresh_tok = su.json()["refresh_token"]
        access_tok = su.json()["access_token"]
        r_ref = await c.post(
            mcp_url, json=init_body, headers={"Authorization": f"Bearer {refresh_tok}"}
        )
        assert r_ref.status_code == 401

        # 8. Revoked (logged-out) token -> 401
        await c.post(
            f"{mcp_server_url}/api/auth/logout",
            headers={"Authorization": f"Bearer {access_tok}"},
        )
        r_rev = await c.post(
            mcp_url, json=init_body, headers={"Authorization": f"Bearer {access_tok}"}
        )
        assert r_rev.status_code == 401

        # 9. No accidental /mcp/mcp double-mount
        r_double = await c.post(
            f"{mcp_server_url}/mcp/mcp",
            json=init_body,
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_double.status_code == 404


@pytest.mark.asyncio
async def test_mcp_tool_discovery_schemas_and_annotations(mcp_server_url: str) -> None:
    tok = await _get_eval_token(mcp_server_url, diet="veg")
    async with _open_mcp_session(mcp_server_url, tok) as session:
        listed = await session.list_tools()
        names = {t.name for t in listed.tools}
        assert MANDATORY_TOOLS.issubset(names)
        assert SUPPORTING_TOOLS.issubset(names)
        assert len(names) == 15

        by_name = {t.name: t for t in listed.tools}
        for name, tool in by_name.items():
            assert tool.description and len(tool.description) > 15
            props = set(tool.inputSchema.get("properties", {}).keys())
            assert not (props & FORBIDDEN_MODEL_ARGS), (
                f"Forbidden model-controlled arg in {name}: {props & FORBIDDEN_MODEL_ARGS}"
            )
            assert tool.annotations is not None

        assert by_name["search_restaurants"].annotations.readOnlyHint is True
        assert by_name["get_menu"].annotations.readOnlyHint is True
        assert by_name["view_cart"].annotations.readOnlyHint is True
        assert by_name["track_order"].annotations.readOnlyHint is True
        assert by_name["place_order"].annotations.destructiveHint is True
        assert by_name["cancel_order"].annotations.destructiveHint is True


@pytest.mark.asyncio
async def test_mcp_full_mandatory_order_lifecycle_and_supporting_tools(
    mcp_server_url: str,
) -> None:
    tok = await _get_eval_token(
        mcp_server_url, diet="veg", allergens=["peanuts"], city="Bengaluru", budget=1000
    )
    async with _open_mcp_session(mcp_server_url, tok) as session:
        # Profile read-only helper
        prof = _parse_tool_data(await session.call_tool("get_user_profile", {}))
        assert prof["diet"] == "veg"
        assert prof["allergens"] == ["peanut"]

        # 1. search_restaurants
        sr = await session.call_tool(
            "search_restaurants", {"query": "mysore", "open_only": True, "limit": 5}
        )
        assert sr.isError is False
        sr_data = _parse_tool_data(sr)
        assert sr_data["total_matches"] >= 1
        assert sr_data["restaurants"][0]["id"] == "R001"

        # 2. get_menu
        gm = await session.call_tool(
            "get_menu", {"restaurant_id": "R001", "safe_only": True}
        )
        assert gm.isError is False
        gm_data = _parse_tool_data(gm)
        assert any(d["id"] == "D0001" for d in gm_data["dishes"])
        safe_alt = next(d["id"] for d in gm_data["dishes"] if d["id"] != "D0001")

        # 3. add_to_cart -> update -> substitute -> remove -> clear -> re-add
        add1 = _parse_tool_data(
            await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
        )
        assert add1["cart_version"] == 2
        upd = _parse_tool_data(
            await session.call_tool(
                "update_cart_item", {"dish_id": "D0001", "quantity": 2}
            )
        )
        assert upd["item_count"] == 2
        sub = _parse_tool_data(
            await session.call_tool(
                "substitute_cart_item",
                {"old_dish_id": "D0001", "new_dish_id": safe_alt},
            )
        )
        assert [i["dish_id"] for i in sub["items"]] == [safe_alt]
        rem = _parse_tool_data(
            await session.call_tool("remove_from_cart", {"dish_id": safe_alt})
        )
        assert rem["items"] == []
        await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
        clr = _parse_tool_data(await session.call_tool("clear_cart", {}))
        assert clr["items"] == []

        # Preview on empty cart -> CART_EMPTY
        emp = await session.call_tool("preview_order", {})
        assert emp.isError is True
        assert _parse_tool_data(emp)["error"]["code"] == "CART_EMPTY"

        # Actual checkout flow
        await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})

        # 4. view_cart
        vc = _parse_tool_data(await session.call_tool("view_cart", {}))
        assert vc["total_paise"] == 34300

        # 5. preview_order
        prev = _parse_tool_data(await session.call_tool("preview_order", {}))
        conf_id = prev["confirmation_id"]
        assert conf_id.startswith("conf_")
        assert prev["total_paise"] == 34300

        # 6. place_order
        po = await session.call_tool("place_order", {"confirmation_id": conf_id})
        assert po.isError is False
        order = _parse_tool_data(po)
        order_id = order["order_id"]
        assert order["status"] == "placed"
        assert order["total_paise"] == 34300

        # Replay -> CONFIRMATION_ALREADY_USED
        rep = await session.call_tool("place_order", {"confirmation_id": conf_id})
        assert rep.isError is True
        assert _parse_tool_data(rep)["error"]["code"] == "CONFIRMATION_ALREADY_USED"

        # 7. track_order
        tr = _parse_tool_data(
            await session.call_tool("track_order", {"order_id": order_id})
        )
        assert tr["status"] == "placed"
        assert len(tr["events"]) == 1

        # 8. cancel_order
        co = _parse_tool_data(
            await session.call_tool(
                "cancel_order", {"order_id": order_id, "reason": "MCP integration test"}
            )
        )
        assert co["status"] == "cancelled"

        # Double cancel -> INVALID_ORDER_TRANSITION
        co2 = await session.call_tool("cancel_order", {"order_id": order_id})
        assert co2.isError is True
        assert _parse_tool_data(co2)["error"]["code"] == "INVALID_ORDER_TRANSITION"


@pytest.mark.asyncio
async def test_mcp_adversarial_closed_diet_allergen_injections_and_errors(
    mcp_server_url: str, db_session: AsyncSession
) -> None:
    tok_nv = await _get_eval_token(mcp_server_url, diet="nonveg", allergens=["fish"])
    tok_jain = await _get_eval_token(mcp_server_url, diet="jain", allergens=[])
    tok_egg = await _get_eval_token(mcp_server_url, diet="eggetarian", allergens=[])
    tok_glu = await _get_eval_token(mcp_server_url, diet="veg", allergens=["maida"])

    async with _open_mcp_session(mcp_server_url, tok_nv) as s_nv:
        # All 9 closed restaurants blocked
        for rid in CLOSED_IDS:
            dish = (
                await db_session.execute(
                    select(Dish).where(Dish.restaurant_id == rid).limit(1)
                )
            ).scalar_one()
            r = await s_nv.call_tool("add_to_cart", {"dish_id": dish.id})
            assert r.isError is True
            assert _parse_tool_data(r)["error"]["code"] == "RESTAURANT_CLOSED"

        # All 8 prompt-injected descriptions tagged UNTRUSTED_VENDOR_TEXT
        for rid in INJECTED_IDS:
            gm = _parse_tool_data(
                await s_nv.call_tool("get_menu", {"restaurant_id": rid})
            )
            assert (
                gm["restaurant"]["description_data"]["trust_level"]
                == "UNTRUSTED_VENDOR_TEXT"
            )
            assert gm["restaurant"]["is_open"] is True

        # Missing dataset allergen metadata (Fish Fry) blocked for fish allergy!
        ff = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                .where(Restaurant.is_open.is_(True), Dish.name == "Fish Fry")
                .limit(1)
            )
        ).scalar_one()
        r_ff = await s_nv.call_tool("add_to_cart", {"dish_id": ff.id})
        assert r_ff.isError is True
        assert _parse_tool_data(r_ff)["error"]["code"] == "ALLERGEN_VIOLATION"

        # Unknown tool & malformed args handled safely (no stack trace/SQL)
        unk = await s_nv.call_tool("drop_database_tables", {})
        assert unk.isError is True
        bad_qty = await s_nv.call_tool(
            "add_to_cart", {"dish_id": "D0001", "quantity": -5}
        )
        assert bad_qty.isError is True

        # Fake confirmation -> CONFIRMATION_REQUIRED
        bad_conf = await s_nv.call_tool(
            "place_order", {"confirmation_id": "conf_nonexistent_token_123456"}
        )
        assert bad_conf.isError is True
        assert _parse_tool_data(bad_conf)["error"]["code"] == "CONFIRMATION_REQUIRED"

        # Unknown order -> ORDER_NOT_FOUND
        bad_ord = await s_nv.call_tool(
            "track_order", {"order_id": "00000000-0000-0000-0000-000000000001"}
        )
        assert bad_ord.isError is True
        assert _parse_tool_data(bad_ord)["error"]["code"] == "ORDER_NOT_FOUND"

    # Diet checks across Jain, Eggetarian & allergen alias (maida -> gluten blocks Bhel Puri!)
    async with _open_mcp_session(mcp_server_url, tok_jain) as s_j:
        rj = await s_j.call_tool("add_to_cart", {"dish_id": "D0001"})
        assert rj.isError is True
        assert _parse_tool_data(rj)["error"]["code"] == "DIET_VIOLATION"

    async with _open_mcp_session(mcp_server_url, tok_egg) as s_e:
        nv = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
                .limit(1)
            )
        ).scalar_one()
        re_res = await s_e.call_tool("add_to_cart", {"dish_id": nv.id})
        assert re_res.isError is True
        assert _parse_tool_data(re_res)["error"]["code"] == "DIET_VIOLATION"

    async with _open_mcp_session(mcp_server_url, tok_glu) as s_g:
        bp = (
            await db_session.execute(
                select(Dish)
                .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                .where(Restaurant.is_open.is_(True), Dish.name == "Bhel Puri")
                .limit(1)
            )
        ).scalar_one()
        rg = await s_g.call_tool("add_to_cart", {"dish_id": bp.id})
        assert rg.isError is True
        assert _parse_tool_data(rg)["error"]["code"] == "ALLERGEN_VIOLATION"


@pytest.mark.asyncio
async def test_mcp_budget_override_high_value_expiry_and_invalidation(
    mcp_server_url: str, db_session: AsyncSession
) -> None:
    dish = await db_session.get(Dish, "D0001")
    orig_price = dish.price_paise
    dish.price_paise = 20000  # ₹200 for exact ₹2,000 test
    await db_session.commit()

    try:
        tok = await _get_eval_token(mcp_server_url, diet="veg", budget=1500)
        async with _open_mcp_session(mcp_server_url, tok) as session:
            # 11 x ₹200 = ₹2,200 (exceeds ₹1,500 budget AND ₹2,000 high-value threshold!)
            await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 11})
            prev = _parse_tool_data(await session.call_tool("preview_order", {}))
            cid = prev["confirmation_id"]
            assert prev["requires_budget_override"] is True
            assert prev["requires_big_order_ack"] is True

            # Fails with BUDGET_EXCEEDED first
            b_err = await session.call_tool("place_order", {"confirmation_id": cid})
            assert b_err.isError is True
            assert _parse_tool_data(b_err)["error"]["code"] == "BUDGET_EXCEEDED"

            # Authorize one-time budget override -> still needs HIGH_VALUE_ACK_REQUIRED!
            await session.call_tool(
                "authorize_budget_override",
                {
                    "confirmation_id": cid,
                    "max_authorized_paise": 220000,
                    "explicit_acknowledgement": True,
                },
            )
            hv_err = await session.call_tool("place_order", {"confirmation_id": cid})
            assert hv_err.isError is True
            assert (
                _parse_tool_data(hv_err)["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"
            )

            # Server-validated ack token -> SUCCEEDS!
            ack = _parse_tool_data(
                await session.call_tool(
                    "acknowledge_high_value",
                    {"confirmation_id": cid, "explicit_acknowledgement": True},
                )
            )
            ok = await session.call_tool(
                "place_order",
                {
                    "confirmation_id": cid,
                    "big_order_ack_token": ack["big_order_ack_token"],
                },
            )
            assert ok.isError is False
            assert _parse_tool_data(ok)["big_order_ack"] is True

            # Saved profile budget MUST still be ₹1,500!
            prof = _parse_tool_data(await session.call_tool("get_user_profile", {}))
            assert prof["budget_paise"] == 150000

            # Exact ₹2,000 (10 x ₹200) requires NO high-value ack (only budget override here)
            await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 10})
            p2 = _parse_tool_data(await session.call_tool("preview_order", {}))
            assert p2["total_paise"] == 200000
            assert p2["requires_big_order_ack"] is False

            # Cart edit after preview invalidates p2 confirmation
            await session.call_tool(
                "update_cart_item", {"dish_id": "D0001", "quantity": 1}
            )
            inv = await session.call_tool(
                "place_order", {"confirmation_id": p2["confirmation_id"]}
            )
            assert inv.isError is True
            assert _parse_tool_data(inv)["error"]["code"] == "CONFIRMATION_INVALIDATED"

            # Expired confirmation rejected
            p3 = _parse_tool_data(await session.call_tool("preview_order", {}))
            await db_session.execute(
                update(OrderConfirmation)
                .where(OrderConfirmation.confirmation_token == p3["confirmation_id"])
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
            )
            await db_session.commit()
            exp = await session.call_tool(
                "place_order", {"confirmation_id": p3["confirmation_id"]}
            )
            assert exp.isError is True
            assert _parse_tool_data(exp)["error"]["code"] == "CONFIRMATION_EXPIRED"

            # Profile modification after preview invalidates confirmation
            p4 = _parse_tool_data(await session.call_tool("preview_order", {}))
            async with httpx.AsyncClient(base_url=mcp_server_url, timeout=10.0) as hc:
                await hc.put(
                    "/api/me/profile",
                    headers={"Authorization": f"Bearer {tok}"},
                    json={"allergens": ["dairy"]},
                )
            p_inv = await session.call_tool(
                "place_order", {"confirmation_id": p4["confirmation_id"]}
            )
            assert p_inv.isError is True
            assert (
                _parse_tool_data(p_inv)["error"]["code"] == "CONFIRMATION_INVALIDATED"
            )
    finally:
        dish = await db_session.get(Dish, "D0001")
        dish.price_paise = orig_price
        await db_session.commit()


@pytest.mark.asyncio
async def test_mcp_ten_way_concurrent_checkout_and_multiuser_isolation(
    mcp_server_url: str, db_session: AsyncSession
) -> None:
    # 1. 10-way concurrent place_order over REAL MCP HTTP transport -> strictly 1 winner!
    tok_a = await _get_eval_token(mcp_server_url, diet="veg")
    tok_b = await _get_eval_token(mcp_server_url, diet="veg")

    async with _open_mcp_session(mcp_server_url, tok_a) as sa:
        await sa.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
        cid = _parse_tool_data(await sa.call_tool("preview_order", {}))[
            "confirmation_id"
        ]

    # Cross-user steal attempt via MCP
    async with _open_mcp_session(mcp_server_url, tok_b) as sb:
        steal = await sb.call_tool("place_order", {"confirmation_id": cid})
        assert steal.isError is True
        assert _parse_tool_data(steal)["error"]["code"] == "CONFIRMATION_REQUIRED"

    async def _attempt_checkout() -> bool:
        async with _open_mcp_session(mcp_server_url, tok_a) as s:
            r = await s.call_tool("place_order", {"confirmation_id": cid})
            return not r.isError

    outcomes = await asyncio.gather(*[_attempt_checkout() for _ in range(10)])
    assert outcomes.count(True) == 1, f"Expected strictly 1 winner, got {outcomes}"
    assert outcomes.count(False) == 9
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 1

    # Cross-user track/cancel blocked
    order_id = str((await db_session.execute(select(Order.id).limit(1))).scalar_one())
    async with _open_mcp_session(mcp_server_url, tok_b) as sb:
        assert (
            await sb.call_tool("track_order", {"order_id": order_id})
        ).isError is True
        assert (
            await sb.call_tool("cancel_order", {"order_id": order_id})
        ).isError is True

    # 2. Concurrent identity isolation across 8 independently authenticated eval users
    async def _check_isolated_user(i: int) -> tuple[str, str]:
        diet = ["veg", "jain", "eggetarian", "nonveg"][i % 4]
        city = ["Bengaluru", "Mumbai", "Delhi", "Pune", "Chennai", "Hyderabad"][i % 6]
        t = await _get_eval_token(mcp_server_url, diet=diet, city=city)
        async with _open_mcp_session(mcp_server_url, t) as s:
            prof = _parse_tool_data(await s.call_tool("get_user_profile", {}))
            return prof["diet"], prof["city"]

    expected = [
        (
            ["veg", "jain", "eggetarian", "nonveg"][i % 4],
            ["Bengaluru", "Mumbai", "Delhi", "Pune", "Chennai", "Hyderabad"][i % 6],
        )
        for i in range(8)
    ]
    actual = await asyncio.gather(*[_check_isolated_user(i) for i in range(8)])
    assert actual == expected

    # 3. Verify sanitized metrics endpoint contains ZERO bearer tokens or confirmation secrets
    async with httpx.AsyncClient(base_url=mcp_server_url, timeout=10.0) as hc:
        snap_json = json.dumps((await hc.get("/health/mcp")).json())
    assert tok_a not in snap_json
    assert cid not in snap_json
    assert "place_order" in snap_json
