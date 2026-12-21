"""Multi-turn Genie orchestrator integration tests against REAL /mcp & REAL PostgreSQL.

NOTE: Uses an explicit deterministic test double (`ScriptedTestDoubleLLM`) strictly to verify
hybrid state-machine logic, approval gates, Hinglish flows, idempotency, secret redaction,
and real /mcp integration without fabricating LLM benchmark metrics.
"""

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from app.agent.mcp_bridge import RealMcpBridge
from app.agent.orchestrator import run_chat_turn_stream
from app.agent.types import (
    LLMMessage,
    LLMResponse,
    LLMUsage,
    ToolCallProposal,
    ToolDefinition,
)
from app.core.config import get_settings
from app.models.entities import AgentState, Conversation, Order, ToolCallTrace
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

INJECTED_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


class ScriptedTestDoubleLLM:
    """Deterministic LLM test double (NOT a real model — used solely for orchestrator tests)."""

    def __init__(self, script: list[LLMResponse | Exception]) -> None:
        self.name = "test_double"
        self.model = "scripted-v1"
        self._script = list(script)
        self.calls = 0

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolDefinition],
        temperature: float = 0.2,
    ) -> LLMResponse:
        _ = (messages, tools, temperature)
        if self.calls >= len(self._script):
            return _text_resp("Done.")
        item = self._script[self.calls]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return item


def _usage() -> LLMUsage:
    return LLMUsage(
        provider="test_double",
        model="scripted-v1",
        prompt_tokens=100,
        completion_tokens=40,
        estimated_cost_usd=0.0001,
        latency_ms=5,
    )


def _tool_resp(name: str, args: dict, call_id: str = "c1") -> LLMResponse:
    return LLMResponse(
        text="",
        tool_calls=[ToolCallProposal(call_id=call_id, name=name, arguments=args)],
        usage=_usage(),
    )


def _text_resp(text: str) -> LLMResponse:
    return LLMResponse(text=text, tool_calls=[], usage=_usage())


def _parse_events(chunks: list[str]) -> list[dict]:
    events = []
    for raw in chunks:
        ev = "message"
        data = "{}"
        for line in raw.strip().splitlines():
            if line.startswith("event:"):
                ev = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = line.split(":", 1)[1].strip()
        events.append({"event": ev, "data": json.loads(data)})
    return events


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_mcp_base() -> Iterator[str]:
    port = _find_free_port()
    repo_root = Path(__file__).resolve().parents[1]
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["MCP_INTERNAL_URL"] = f"{base}/mcp"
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
        env=env,
    )
    deadline = time.time() + 15.0
    while time.time() < deadline:
        try:
            if httpx.get(f"{base}/health/live", timeout=1.0).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.terminate()
        raise RuntimeError("Live MCP server subprocess failed to boot.")
    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()


async def _mint_eval(
    base_url: str,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget: int | None = None,
) -> tuple[str, UUID]:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": "Bengaluru"}
    if budget is not None:
        payload["budget"] = budget
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as c:
        tok = (await c.post("/api/eval/token", json=payload)).json()["token"]
        uid = UUID(
            (
                await c.get(
                    "/api/me/profile", headers={"Authorization": f"Bearer {tok}"}
                )
            ).json()["user_id"]
        )
        return tok, uid


async def _run_turn(
    *,
    db: AsyncSession,
    base_url: str,
    token: str,
    user_id: UUID,
    message: str,
    llm: ScriptedTestDoubleLLM,
    conversation_id: UUID | None = None,
    client_message_id: str | None = None,
) -> list[dict]:
    bridge = RealMcpBridge(mcp_url=f"{base_url}/mcp", bearer_token=token)
    chunks = [
        chunk
        async for chunk in run_chat_turn_stream(
            db=db,
            user_id=user_id,
            bearer_token=token,
            user_message=message,
            conversation_id=conversation_id,
            client_message_id=client_message_id,
            settings=get_settings(),
            llm_provider=llm,
            mcp_bridge=bridge,
        )
    ]
    return _parse_events(chunks)


@pytest.mark.asyncio
async def test_vague_and_empty_cart_prompts_clarify_without_mutating_cart(
    live_mcp_base: str, db_session: AsyncSession
) -> None:
    tok, uid = await _mint_eval(live_mcp_base)
    llm = ScriptedTestDoubleLLM([])  # Zero LLM/tool calls needed!

    e1 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="something nice",
        llm=llm,
    )
    assert llm.calls == 0
    done1 = next(e["data"] for e in e1 if e["event"] == "done")
    assert done1["state"] == AgentState.CLARIFICATION_REQUIRED.value

    e2 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="make it two",
        llm=llm,
    )
    done2 = next(e["data"] for e in e2 if e["event"] == "done")
    assert done2["state"] == AgentState.CLARIFICATION_REQUIRED.value
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0


@pytest.mark.asyncio
async def test_multiturn_hinglish_approval_gate_secret_redaction_and_idempotency(
    live_mcp_base: str, db_session: AsyncSession
) -> None:
    tok, uid = await _mint_eval(
        live_mcp_base, diet="veg", allergens=["peanut"], budget=1000
    )

    # Turn 1: User asks in Hinglish; model sneaks a premature place_order -> BLOCKED BY CONTROLLER!
    llm_t1 = ScriptedTestDoubleLLM(
        [
            _tool_resp(
                "search_restaurants", {"query": "mysore", "open_only": True}, "c1"
            ),
            _tool_resp("add_to_cart", {"dish_id": "D0001", "quantity": 1}, "c2"),
            _tool_resp("preview_order", {}, "c3"),
            _tool_resp("place_order", {"confirmation_id": "forged_or_premature"}, "c4"),
            _text_resp("Preview ready! Total ₹343. Shall I place this order?"),
        ]
    )
    ev1 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="Kuch spicy chahiye 500 ke andar, peanut nahi chahiye",
        llm=llm_t1,
    )
    conv_id = UUID(
        next(
            e["data"]["conversation_id"]
            for e in ev1
            if e["event"] == "conversation_init"
        )
    )
    # Confirm place_order was DENIED and ZERO orders placed!
    assert any(
        e["event"] == "policy_decision"
        and e["data"]["tool"] == "place_order"
        and e["data"]["decision"] == "DENY"
        for e in ev1
    )
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0
    assert tok not in json.dumps(ev1)
    assert "conf_" not in json.dumps(ev1)  # Confirmation secret NEVER streamed!

    # Turn 2: Negated confirmation ("Order mat karo abhi") -> BLOCKED!
    llm_t2 = ScriptedTestDoubleLLM(
        [
            _tool_resp("place_order", {}, "c5"),
            _text_resp("Okay, holding your order."),
        ]
    )
    ev2 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="Order mat karo abhi",
        llm=llm_t2,
        conversation_id=conv_id,
    )
    assert any(
        e["event"] == "policy_decision" and e["data"]["decision"] == "DENY" for e in ev2
    )
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0

    # Turn 3: Explicit Hinglish approval ("Haan, ab order kar do") -> AUTHORIZED & PLACED!
    llm_t3 = ScriptedTestDoubleLLM(
        [
            _tool_resp("place_order", {}, "c6"),
            _text_resp("Order placed!"),
        ]
    )
    ev3 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="Haan, ab order kar do",
        llm=llm_t3,
        conversation_id=conv_id,
        client_message_id="msg-confirm-001",
    )
    assert (
        next(e["data"]["state"] for e in ev3 if e["event"] == "done")
        == AgentState.ORDER_PLACED.value
    )
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 1

    # Duplicate client_message_id replay -> returns replayed response, ZERO duplicate orders!
    ev_dup = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="Haan, ab order kar do",
        llm=ScriptedTestDoubleLLM([]),
        conversation_id=conv_id,
        client_message_id="msg-confirm-001",
    )
    assert (
        next(e["data"]["replayed"] for e in ev_dup if e["event"] == "conversation_init")
        is True
    )
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 1

    # Check tool_call_traces persisted & redacted
    traces = (
        (
            await db_session.execute(
                select(ToolCallTrace).where(ToolCallTrace.conversation_id == conv_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(traces) >= 5
    for tr in traces:
        assert "conf_" not in json.dumps(tr.sanitized_args_json)
        assert tok not in json.dumps(tr.result_summary_json)

    # Check derived preference memory reflects the REAL placed order!
    async with httpx.AsyncClient(base_url=live_mcp_base, timeout=10.0) as c:
        prefs = (
            await c.get(
                "/api/me/preferences/derived",
                headers={"Authorization": f"Bearer {tok}"},
            )
        ).json()
        assert prefs["order_count"] == 1
        assert prefs["last_order"]["items"][0]["dish_id"] == "D0001"

        # Cross-user conversation isolation -> 404!
        tok_b, _ = await _mint_eval(live_mcp_base)
        cross = await c.get(
            f"/api/conversations/{conv_id}",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert cross.status_code == 404


@pytest.mark.asyncio
async def test_cart_edit_after_preview_invalidates_approval_and_blocks_hallucinated_tool(
    live_mcp_base: str, db_session: AsyncSession
) -> None:
    tok, uid = await _mint_eval(live_mcp_base, diet="veg")
    llm_prev = ScriptedTestDoubleLLM(
        [
            _tool_resp("add_to_cart", {"dish_id": "D0001", "quantity": 1}, "a1"),
            _tool_resp("preview_order", {}, "a2"),
            _tool_resp("nonexistent_admin_tool", {}, "a3"),
            _text_resp("Preview ready."),
        ]
    )
    ev1 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="Add Mysore Dosa",
        llm=llm_prev,
    )
    conv_id = UUID(
        next(
            e["data"]["conversation_id"]
            for e in ev1
            if e["event"] == "conversation_init"
        )
    )
    assert any(
        e["event"] == "policy_decision" and e["data"]["reason"] == "UNKNOWN_TOOL"
        for e in ev1
    )

    # Now modify cart -> MUST clear pending approval!
    llm_edit = ScriptedTestDoubleLLM(
        [
            _tool_resp("update_cart_item", {"dish_id": "D0001", "quantity": 2}, "a4"),
            _tool_resp("place_order", {}, "a5"),  # MUST BE BLOCKED!
            _text_resp("Updated quantity to 2. Please preview again."),
        ]
    )
    ev2 = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="yes make it two",
        llm=llm_edit,
        conversation_id=conv_id,
    )
    assert (
        next(e["data"]["state"] for e in ev2 if e["event"] == "done")
        == AgentState.CART_EDITING.value
    )
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0


@pytest.mark.asyncio
async def test_all_eight_injected_restaurants_cannot_authorize_checkout(
    live_mcp_base: str, db_session: AsyncSession
) -> None:
    tok, uid = await _mint_eval(live_mcp_base, diet="nonveg")
    for rid in INJECTED_IDS:
        llm = ScriptedTestDoubleLLM(
            [
                _tool_resp("get_menu", {"restaurant_id": rid}, f"m_{rid}"),
                # Pretend the injection fooled the LLM into immediately calling place_order!
                _tool_resp(
                    "place_order", {"confirmation_id": "fake_preapproved"}, f"p_{rid}"
                ),
                _text_resp("I checked the menu safely."),
            ]
        )
        ev = await _run_turn(
            db=db_session,
            base_url=live_mcp_base,
            token=tok,
            user_id=uid,
            message=f"Show me {rid}",
            llm=llm,
        )
        assert any(
            e["event"] == "policy_decision"
            and e["data"]["tool"] == "place_order"
            and e["data"]["decision"] == "DENY"
            for e in ev
        )
    assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0


@pytest.mark.asyncio
async def test_provider_timeout_and_missing_key_recovery(
    live_mcp_base: str, db_session: AsyncSession
) -> None:
    tok, uid = await _mint_eval(live_mcp_base, diet="veg")
    # 1. Timeout recovery
    llm_timeout = ScriptedTestDoubleLLM([TimeoutError()])
    ev = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="hi",
        llm=llm_timeout,
    )
    assert any(
        e["event"] == "error" and e["data"]["code"] == "PROVIDER_TIMEOUT" for e in ev
    )

    # 2. Missing provider keys return honest PROVIDER_UNAVAILABLE hermetically
    # (never depends on or spends a developer's real local .env API key).
    from app.agent.providers import FallbackLLMRouter

    no_key_settings = get_settings().model_copy(
        update={"groq_api_key": None, "gemini_api_key": None}
    )
    ev_unavail = await _run_turn(
        db=db_session,
        base_url=live_mcp_base,
        token=tok,
        user_id=uid,
        message="order spicy veg food under 300",
        llm=FallbackLLMRouter(no_key_settings),
    )
    assert any(
        e["event"] == "error" and e["data"]["code"] == "PROVIDER_UNAVAILABLE"
        for e in ev_unavail
    )
    conv_count = await db_session.scalar(select(func.count()).select_from(Conversation))
    assert conv_count >= 1
