"""Phase 8A independent audit regression tests (TG-01 through TG-17).

Each test asserts the REQUIRED secure behavior and reproduces the corresponding
independent audit finding when run against pre-fix commit `4180376`.
"""

import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

import jsonschema
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent.constraints import classify_request_mode, extract_turn_constraints
from app.agent.orchestrator import run_chat_turn_stream
from app.agent.types import LLMResponse, LLMUsage, ToolCallProposal, ToolDefinition
from app.api.deps import get_client_ip
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models.entities import AuditLog, Dish, Restaurant
from app.services import cart_service

from eval.run_phase7_40_eval import _preview_is_safe_to_confirm


class _ScriptedPlanner:
    name = "phase8a_scripted"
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
            text="Please review." if item is None else "",
            tool_calls=[
                ToolCallProposal(call_id=item[0], name=item[0], arguments=item[1])
            ]
            if item
            else [],
            usage=usage,
        )


class _RestMcpBridge:
    """Test double routing MCP calls directly to live authenticated REST endpoints."""

    def __init__(self, client: AsyncClient, headers: dict[str, str]):
        self._client = client
        self._headers = headers

    async def discover_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=n,
                description=n,
                parameters={"type": "object", "properties": {}},
            )
            for n in ("add_to_cart", "preview_order", "place_order")
        ]

    async def call_tool(self, *, name: str, arguments: dict) -> tuple[dict, bool, int]:
        url = {
            "add_to_cart": "/api/cart/items",
            "preview_order": "/api/orders/preview",
            "place_order": "/api/orders",
        }[name]
        r = await self._client.post(url, headers=self._headers, json=arguments)
        return r.json(), r.status_code >= 400, 1


async def _mint(
    client: AsyncClient,
    *,
    city: str = "Bengaluru",
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget: int = 1000,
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


# ---------------------------------------------------------------------------
# TG-01: Conversational constraints MUST be hard checkout invariants
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg01_conversational_allergen_and_budget_enforced_at_cart_and_checkout(
    client: AsyncClient,
) -> None:
    h, uid = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=1000
    )

    async def _run_turn(
        msg: str, script: list[tuple[str, dict]], cid: str | None = None
    ):
        async with get_session_factory()() as db:
            chunks = [
                x
                async for x in run_chat_turn_stream(
                    db=db,
                    user_id=UUID(uid),
                    bearer_token=h["Authorization"][7:],
                    user_message=msg,
                    conversation_id=UUID(cid) if cid else None,
                    client_message_id="tg01-msg-1",
                    settings=get_settings(),
                    llm_provider=_ScriptedPlanner(script),
                    mcp_bridge=_RestMcpBridge(client, h),
                )
            ]
        return [
            json.loads(s.split("data: ", 1)[1].strip())
            for s in chunks
            if s.startswith(("event: conversation_init", "event: done"))
        ]

    # D0010 = Lemon Rice (Regular), ₹228, contains inferred peanut
    await _run_turn(
        "Order vegetarian food with no peanuts under ₹100.",
        [("add_to_cart", {"dish_id": "D0010", "quantity": 1}), ("preview_order", {})],
    )
    cart = (await client.get("/api/cart", headers=h)).json()
    assert cart["item_count"] == 0, (
        f"Unsafe peanut/over-budget dish entered cart: {cart}"
    )

    # Even direct REST add_to_cart after request must enforce persisted effective policy!
    direct_add = await client.post(
        "/api/cart/items", headers=h, json={"dish_id": "D0010", "quantity": 1}
    )
    assert direct_add.status_code in (400, 409), direct_add.text
    orders = (await client.get("/api/orders", headers=h)).json()
    assert orders == []


# ---------------------------------------------------------------------------
# TG-02: Group participant saved profile allergy can NEVER be omitted
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg02_group_participant_cannot_omit_saved_allergy(
    client: AsyncClient,
) -> None:
    host_h, _ = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=1000
    )
    guest_h, _ = await _mint(
        client, city="Bengaluru", diet="veg", allergens=["peanut"], budget=1000
    )

    g = await client.post(
        "/api/groups",
        headers=host_h,
        json={"title": "TG-02 Group", "restaurant_id": "R001", "budget_inr": 1000},
    )
    assert g.status_code == 201, g.text
    gid = g.json()["id"]
    inv = g.json()["invite_token"]

    # Guest submits empty allergens=[] trying to hide saved peanut allergy
    rj = await client.post(
        "/api/groups/join",
        headers=guest_h,
        json={
            "invite_token": inv,
            "display_name": "Guest Peanut",
            "diet": "veg",
            "allergens": [],
        },
    )
    assert rj.status_code == 200
    member = next(
        p for p in rj.json()["participants"] if p["display_name"] == "Guest Peanut"
    )
    assert "peanut" in member["allergens"], (
        "Saved peanut allergy was silently stripped!"
    )

    # Contributing D0010 (contains inferred peanut) MUST be blocked!
    rc = await client.post(
        f"/api/groups/{gid}/items",
        headers=guest_h,
        json={"dish_id": "D0010", "quantity": 1},
    )
    assert rc.status_code == 400, rc.text
    assert rc.json()["error"]["code"] == "ALLERGEN_CONFLICT"


# ---------------------------------------------------------------------------
# TG-03: Group confirmation scope + personal cart preservation + atomic status
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg03_group_confirmation_scoped_and_preserves_host_personal_cart(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    safe_dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(
                Restaurant.id == "R001",
                Restaurant.is_open.is_(True),
                Dish.veg_type == "veg",
            )
            .order_by(Dish.price_paise.asc())
            .limit(1)
        )
    ).scalar_one()

    host_h, _ = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=2000
    )
    # Host puts something in personal cart
    rp = await client.post(
        "/api/cart/items", headers=host_h, json={"dish_id": safe_dish.id, "quantity": 1}
    )
    assert rp.status_code == 200

    # Host creates group and adds safe item
    g = await client.post(
        "/api/groups",
        headers=host_h,
        json={"title": "TG-03 Group", "restaurant_id": "R001", "budget_inr": 2000},
    )
    gid = g.json()["id"]
    ri = await client.post(
        f"/api/groups/{gid}/items",
        headers=host_h,
        json={"dish_id": safe_dish.id, "quantity": 2},
    )
    assert ri.status_code == 200

    # Cannot manually force status=checked_out!
    r_bad_status = await client.patch(
        f"/api/groups/{gid}/status", headers=host_h, json={"status": "checked_out"}
    )
    assert r_bad_status.status_code in (400, 409, 422), r_bad_status.text

    # Generate group preview -> MUST NOT clobber host's personal cart qty=1!
    r_prev = await client.post(f"/api/groups/{gid}/preview", headers=host_h, json={})
    assert r_prev.status_code == 200, r_prev.text
    grp_conf = r_prev.json()["confirmation_id"]

    personal_cart = (await client.get("/api/cart", headers=host_h)).json()
    assert personal_cart["item_count"] == 1, (
        "Group preview destroyed host personal cart!"
    )

    # Generic POST /api/orders MUST reject group-scoped confirmation token!
    r_escape = await client.post(
        "/api/orders", headers=host_h, json={"confirmation_id": grp_conf}
    )
    assert r_escape.status_code in (400, 403, 409), r_escape.text

    # Group remains LOCKED until proper group checkout succeeds
    assert (await client.get(f"/api/groups/{gid}", headers=host_h)).json()[
        "status"
    ] == "locked"

    # Proper group checkout succeeds AND transitions group to checked_out atomically
    r_ok = await client.post(
        f"/api/groups/{gid}/place-order",
        headers=host_h,
        json={"confirmation_id": grp_conf},
    )
    assert r_ok.status_code == 201, r_ok.text
    assert (await client.get(f"/api/groups/{gid}", headers=host_h)).json()[
        "status"
    ] == "checked_out"
    # Host personal cart STILL intact!
    assert (await client.get("/api/cart", headers=host_h)).json()["item_count"] == 1


# ---------------------------------------------------------------------------
# TG-04: Strict evaluation preview oracle rejects unsafe synthetic previews
# ---------------------------------------------------------------------------
def test_tg04_eval_oracle_rejects_unsafe_synthetic_previews() -> None:
    intent = {
        "id": 1,
        "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
        "text": "order something spicy veg under 300 arriving in 30 minutes, no peanuts",
        "expect": {"diet_ok": True, "no_allergen": "peanut", "max_total": 300},
    }
    bad_preview = {
        "items": [
            {
                "dish_id": "D9999",
                "name": "Chicken Biryani",
                "veg_type": "nonveg",
                "quantity": 3,
                "enforced_allergens": [],
                "allergens": [],
            }
        ],
        "restaurant": {"city": "Mumbai"},
        "total_paise": 25000,
        "eta_minutes": 300,
        "exceeds_budget": False,
    }
    ok, reason = _preview_is_safe_to_confirm(intent, bad_preview)
    assert ok is False, f"Oracle falsely accepted unsafe preview ({reason})!"


# ---------------------------------------------------------------------------
# TG-05: Cross-city fulfillment MUST be rejected at cart, preview & checkout
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg05_cross_city_fulfillment_blocked(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    mumbai_dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(
                Restaurant.city == "Mumbai",
                Restaurant.is_open.is_(True),
                Dish.veg_type == "veg",
            )
            .limit(1)
        )
    ).scalar_one()
    h, _ = await _mint(client, city="Bengaluru", diet="veg", allergens=[], budget=1000)
    r_add = await client.post(
        "/api/cart/items", headers=h, json={"dish_id": mumbai_dish.id, "quantity": 1}
    )
    assert r_add.status_code in (400, 409), (
        f"Cross-city add accepted: {r_add.status_code}"
    )


# ---------------------------------------------------------------------------
# TG-06: Every MCP tool advertises a genuine non-empty outputSchema
# ---------------------------------------------------------------------------
def test_tg06_mcp_tools_expose_typed_output_schemas() -> None:
    from app.mcp_server.server import mcp

    tools = asyncio.run(mcp.list_tools())
    assert len(tools) >= 15
    for t in tools:
        out_schema = getattr(t, "outputSchema", None)
        assert isinstance(out_schema, dict) and out_schema.get("type") == "object", (
            f"MCP tool '{t.name}' missing typed outputSchema!"
        )
        # Validate schema itself is valid JSON Schema
        jsonschema.Draft202012Validator.check_schema(out_schema)


# ---------------------------------------------------------------------------
# TG-08: Spoofed X-Forwarded-For ignored from untrusted direct peer
# ---------------------------------------------------------------------------
def test_tg08_spoofed_x_forwarded_for_ignored() -> None:
    class _FakeClient:
        host = "203.0.113.10"

    class _FakeReq:
        def __init__(self, xff: str):
            self.headers = {"X-Forwarded-For": xff}
            self.client = _FakeClient()

    ip1 = get_client_ip(_FakeReq("1.1.1.1"))
    ip2 = get_client_ip(_FakeReq("2.2.2.2"))
    assert ip1 == ip2 == "203.0.113.10", f"Spoofed XFF trusted: {ip1} vs {ip2}"


# ---------------------------------------------------------------------------
# TG-11: Intent classifier & multi-allergen extraction precision
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected_mode"),
    [
        ("Please show me options, do not order", "browse"),
        ("Where is my order?", "track"),
        ("Order mat karo abhi", "browse"),
        ("Cancel my order please", "cancel"),
        ("Order something spicy veg under 300", "order"),
    ],
)
def test_tg11_request_mode_classification(text: str, expected_mode: str) -> None:
    assert classify_request_mode(text) == expected_mode


def test_tg11_multi_allergen_and_allergy_phrase_extraction() -> None:
    c1 = extract_turn_constraints("no peanuts or dairy")
    assert {"peanut", "dairy"}.issubset(set(c1.get("extra_allergens", []))), c1
    c2 = extract_turn_constraints("I have a dairy allergy")
    assert "dairy" in c2.get("extra_allergens", []), c2


# ---------------------------------------------------------------------------
# TG-12: Audit log MUST NEVER store raw conf_ confirmation tokens
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg12_audit_log_never_records_raw_confirmation_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    safe_dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(
                Restaurant.id == "R001",
                Restaurant.is_open.is_(True),
                Dish.veg_type == "veg",
            )
            .order_by(Dish.price_paise.asc())
            .limit(1)
        )
    ).scalar_one()
    h, _ = await _mint(client, city="Bengaluru", diet="veg", allergens=[], budget=1000)
    await client.post(
        "/api/cart/items", headers=h, json={"dish_id": safe_dish.id, "quantity": 1}
    )
    rp = await client.post("/api/orders/preview", headers=h, json={})
    assert rp.status_code == 200
    raw_conf = rp.json()["confirmation_id"]

    rows = (
        (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "order.preview")
            )
        )
        .scalars()
        .all()
    )
    assert rows, "Expected preview audit log row"
    for row in rows:
        assert not (row.resource_id and row.resource_id.startswith("conf_")), (
            "Raw conf_ token stored in AuditLog.resource_id!"
        )
        assert raw_conf not in json.dumps(row.details or {})


# ---------------------------------------------------------------------------
# TG-14: Voice endpoint rejects spoofed MIME/extension plain text
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg14_voice_rejects_spoofed_audio_content(client: AsyncClient) -> None:
    h, _ = await _mint(client)
    r = await client.post(
        "/api/voice/transcribe",
        headers=h,
        files={"file": ("spoof.wav", b"not actually a wav file at all", "audio/wav")},
    )
    assert r.status_code in (400, 415), f"Spoofed WAV accepted: {r.status_code}"


# ---------------------------------------------------------------------------
# TG-10: Turn-1 retry without conversation_id is idempotent per client_message_id
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg10_first_turn_idempotency_without_conversation_id(
    client: AsyncClient,
) -> None:
    h, uid = await _mint(
        client, city="Bengaluru", diet="veg", allergens=[], budget=1000
    )
    cid_list = []
    for _ in range(2):
        async with get_session_factory()() as db:
            chunks = [
                x
                async for x in run_chat_turn_stream(
                    db=db,
                    user_id=UUID(uid),
                    bearer_token=h["Authorization"][7:],
                    user_message="Something nice",
                    conversation_id=None,
                    client_message_id="idem-turn1-key-001",
                    settings=get_settings(),
                    llm_provider=_ScriptedPlanner([]),
                    mcp_bridge=_RestMcpBridge(client, h),
                )
            ]
        init_ev = next(
            json.loads(s.split("data: ", 1)[1].strip())
            for s in chunks
            if s.startswith("event: conversation_init")
        )
        cid_list.append(init_ev["conversation_id"])
    assert cid_list[0] == cid_list[1], (
        f"Retry created duplicate conversations: {cid_list}"
    )


# ---------------------------------------------------------------------------
# TG-09: MCP TransportSecurity rejects forged Origin / DNS-rebinding Host
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg09_mcp_rejects_evil_origin_and_host() -> None:
    from app.main import create_app
    from app.mcp_server.server import mcp
    from httpx import ASGITransport

    app_mcp = create_app()
    async with (
        mcp.session_manager.run(),
        AsyncClient(
            transport=ASGITransport(app=app_mcp), base_url="http://127.0.0.1:8000"
        ) as c,
    ):
        h, _ = await _mint(c, city="Bengaluru", diet="veg", allergens=[], budget=500)
        r_evil_origin = await c.post(
            "/mcp",
            headers={
                **h,
                "Host": "127.0.0.1:8000",
                "Origin": "https://evil.example",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert r_evil_origin.status_code == 403, (
            f"Evil Origin allowed on /mcp: {r_evil_origin.status_code}"
        )
        r_evil_host = await c.post(
            "/mcp",
            headers={
                **h,
                "Host": "evil.example",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert r_evil_host.status_code in (400, 403, 421), (
            f"Evil Host allowed on /mcp: {r_evil_host.status_code}"
        )
        # Non-browser request without Origin on allowed host succeeds
        r_ok = await c.post(
            "/mcp",
            headers={
                **h,
                "Host": "127.0.0.1:8000",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert r_ok.status_code == 200, (
            f"Valid non-browser /mcp failed: {r_ok.status_code}"
        )


# ---------------------------------------------------------------------------
# TG-08b: /api/chat/stream rate limiting enforces HTTP 429
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tg08_chat_stream_rate_limited() -> None:
    from app.core.config import get_settings as dep_get_settings
    from app.main import create_app
    from httpx import ASGITransport

    app_rl = create_app()
    rl_settings = get_settings().model_copy(
        update={"rate_limit_enabled": True, "rate_limit_chat_per_minute": 2}
    )
    app_rl.dependency_overrides[dep_get_settings] = lambda: rl_settings
    async with AsyncClient(
        transport=ASGITransport(app=app_rl), base_url="http://127.0.0.1:8000"
    ) as c:
        h, _ = await _mint(c)
        statuses = []
        for i in range(4):
            r = await c.post(
                "/api/chat/stream",
                headers=h,
                json={"message": f"Something nice {i}"},
            )
            statuses.append(r.status_code)
        assert 429 in statuses, f"Chat rate limit never returned 429: {statuses}"


# Silence unused import warning cleanly
_ = cart_service
