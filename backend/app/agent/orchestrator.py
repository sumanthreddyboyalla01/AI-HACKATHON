"""Hybrid Genie conversational orchestrator over real authenticated /mcp tools.

Enforces OUTSIDE the LLM:
- Explicit approval gates (budget override -> high-value >₹2,000 -> final place_order)
- Cart mutation invalidation of pending approvals
- Persistent constraints merging (never loosens profile safety rules)
- Duplicate message idempotency (client_message_id) & concurrent turn row locking
- Max tool calls per turn, bounded wall-clock timeout, repeated-action detection
- Secret redaction in all traces & SSE events
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.constraints import (
    detect_language_hint,
    extract_turn_constraints,
    merge_constraints,
)
from app.agent.mcp_bridge import RealMcpBridge, sanitize_for_trace
from app.agent.memory import derive_user_order_preferences
from app.agent.prompts import GENIE_SYSTEM_PROMPT, build_trusted_context_block
from app.agent.providers import FallbackLLMRouter, LLMProvider
from app.agent.state_machine import (
    CART_MUTATING_TOOLS,
    ApprovalClassification,
    classify_user_approval,
    is_empty_cart_quantity_only_request,
    is_overly_vague_request,
    is_tool_authorized,
)
from app.agent.types import LLMMessage, ProviderUnavailableError, ToolDefinition
from app.core.config import Settings
from app.db.base import utc_now
from app.models.entities import (
    AgentState,
    AgentUsageRecord,
    Conversation,
    ConversationMessage,
    ToolCallTrace,
    UserProfile,
)


def _public_pending_approval(pending: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return non-secret summary of pending approval safe for SSE and LLM context."""
    if not pending:
        return None
    return {
        "stage": pending.get("stage"),
        "cart_version": pending.get("cart_version"),
        "restaurant_id": pending.get("restaurant_id"),
        "restaurant_name": pending.get("restaurant_name"),
        "total_paise": pending.get("total_paise"),
        "total_inr": round((pending.get("total_paise") or 0) / 100.0, 2),
        "eta_minutes": pending.get("eta_minutes"),
        "items": pending.get("items", []),
        "delivery_address": pending.get("delivery_address"),
        "requires_budget_override": bool(pending.get("requires_budget_override")),
        "budget_override_authorized": bool(pending.get("budget_override_authorized")),
        "requires_big_order_ack": bool(pending.get("requires_big_order_ack")),
        "big_order_acked": bool(pending.get("big_order_acked")),
    }


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(sanitize_for_trace(data), default=str)}\n\n"


def _transition_state(conv: Conversation, target: AgentState) -> None:
    conv.state = target
    conv.version += 1
    conv.updated_at = utc_now()


def _advance_pending_stage(pending: dict[str, Any]) -> AgentState:
    """Determine next strict approval gate from server-held preview state."""
    if pending.get("requires_budget_override") and not pending.get("budget_override_authorized"):
        pending["stage"] = AgentState.BUDGET_APPROVAL_REQUIRED.value
        return AgentState.BUDGET_APPROVAL_REQUIRED
    if pending.get("requires_big_order_ack") and not pending.get("big_order_acked"):
        pending["stage"] = AgentState.HIGH_VALUE_APPROVAL_REQUIRED.value
        return AgentState.HIGH_VALUE_APPROVAL_REQUIRED
    pending["stage"] = AgentState.AWAITING_ORDER_CONFIRMATION.value
    return AgentState.AWAITING_ORDER_CONFIRMATION


async def _load_or_create_conversation(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID | None,
    first_message: str,
) -> tuple[Conversation, bool]:
    if conversation_id is None:
        conv = Conversation(
            user_id=user_id,
            title=first_message[:80].strip() or "New Order",
            state=AgentState.IDLE,
            version=1,
            constraints_json={},
        )
        db.add(conv)
        await db.flush()
        return conv, True

    conv = (
        await db.execute(
            select(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if conv is None:
        raise PermissionError("Conversation not found.")
    return conv, False


async def run_chat_turn_stream(
    *,
    db: AsyncSession,
    user_id: UUID,
    bearer_token: str,
    user_message: str,
    conversation_id: UUID | None,
    client_message_id: str | None,
    settings: Settings,
    llm_provider: LLMProvider | None = None,
    mcp_bridge: RealMcpBridge | None = None,
) -> AsyncIterator[str]:
    """Execute one authenticated Genie turn and yield structured SSE event strings."""
    turn_start = time.perf_counter()
    provider = llm_provider or FallbackLLMRouter(settings)
    bridge = mcp_bridge or RealMcpBridge(
        mcp_url=settings.mcp_internal_url, bearer_token=bearer_token
    )

    try:
        conv, created = await _load_or_create_conversation(
            db, user_id=user_id, conversation_id=conversation_id, first_message=user_message
        )
    except PermissionError:
        yield _sse_event(
            "error",
            {"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found."},
        )
        yield _sse_event("done", {"status": "error"})
        return

    # Idempotency check for duplicate retried user messages
    if client_message_id:
        existing_msg = (
            await db.execute(
                select(ConversationMessage).where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.client_message_id == client_message_id,
                )
            )
        ).scalar_one_or_none()
        if existing_msg is not None:
            # Return latest assistant message cleanly without re-executing side effects!
            last_asst = (
                await db.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.conversation_id == conv.id,
                        ConversationMessage.role == "assistant",
                    )
                    .order_by(ConversationMessage.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            yield _sse_event(
                "conversation_init",
                {
                    "conversation_id": str(conv.id),
                    "created": False,
                    "replayed": True,
                    "state": conv.state.value,
                },
            )
            if last_asst is not None:
                yield _sse_event("text_delta", {"text": last_asst.content})
            yield _sse_event("done", {"status": "replayed", "state": conv.state.value})
            await db.commit()
            return

    lang_hint = detect_language_hint(user_message)
    user_msg_row = ConversationMessage(
        conversation_id=conv.id,
        role="user",
        content=user_message,
        client_message_id=client_message_id,
        language_hint=lang_hint,
    )
    db.add(user_msg_row)
    await db.flush()

    yield _sse_event(
        "conversation_init",
        {
            "conversation_id": str(conv.id),
            "created": created,
            "replayed": False,
            "state": conv.state.value,
            "language_hint": lang_hint,
        },
    )

    # Load authoritative profile summary & order-derived preference memory
    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
    ).scalar_one()
    profile_summary = {
        "diet": profile.diet.value,
        "allergens": sorted({a.lower() for a in profile.allergens}),
        "city": profile.city,
        "budget_inr": (profile.budget_paise // 100) if profile.budget_paise is not None else None,
        "budget_paise": profile.budget_paise,
    }
    derived_prefs = await derive_user_order_preferences(db, user_id=user_id)

    # Deterministically extract & merge turn constraints without dropping earlier safety prefs
    turn_constraints = extract_turn_constraints(user_message)
    conv.constraints_json = merge_constraints(conv.constraints_json, turn_constraints)

    # Classify explicit approval deterministically BEFORE calling LLM
    approval_class = classify_user_approval(user_message)
    prior_state = conv.state
    pending = dict(conv.pending_approval_json) if conv.pending_approval_json else None
    has_preview_in_prior_turn = pending is not None

    # Early deterministic clarification guardrails (zero wasted LLM/tool calls for empty vague!)
    if prior_state in (AgentState.IDLE, AgentState.CLARIFICATION_REQUIRED):
        if is_overly_vague_request(user_message):
            clarify_text = (
                "I'd love to help! What cuisine or meal type are you in the mood for, "
                "and do you have a spice or budget preference?"
            )
            _transition_state(conv, AgentState.CLARIFICATION_REQUIRED)
            db.add(
                ConversationMessage(
                    conversation_id=conv.id,
                    role="assistant",
                    content=clarify_text,
                    language_hint="en",
                )
            )
            await db.commit()
            yield _sse_event("text_delta", {"text": clarify_text})
            yield _sse_event("done", {"status": "ok", "state": conv.state.value})
            return
        if is_empty_cart_quantity_only_request(user_message):
            clarify_text = (
                "Your cart is currently empty — which dish or restaurant would you like two of?"
            )
            _transition_state(conv, AgentState.CLARIFICATION_REQUIRED)
            db.add(
                ConversationMessage(
                    conversation_id=conv.id,
                    role="assistant",
                    content=clarify_text,
                    language_hint=lang_hint,
                )
            )
            await db.commit()
            yield _sse_event("text_delta", {"text": clarify_text})
            yield _sse_event("done", {"status": "ok", "state": conv.state.value})
            return

    # Discover live MCP tool schemas dynamically
    try:
        tools: list[ToolDefinition] = await asyncio.wait_for(
            bridge.discover_tools(), timeout=settings.llm_timeout_seconds
        )
    except Exception as exc:  # noqa: BLE001 — honest failure surfaced via SSE
        yield _sse_event(
            "error",
            {
                "code": "MCP_UNAVAILABLE",
                "message": f"Unable to connect to MCP server ({type(exc).__name__}).",
            },
        )
        _transition_state(conv, AgentState.ERROR)
        await db.commit()
        yield _sse_event("done", {"status": "error", "state": conv.state.value})
        return

    tool_names = {t.name for t in tools}

    # Build bounded conversation history + trusted system context block
    history_rows = (
        (
            await db.execute(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conv.id)
                .order_by(ConversationMessage.created_at.desc())
                .limit(settings.agent_max_history_messages)
            )
        )
        .scalars()
        .all()
    )
    history_rows.reverse()

    trusted_ctx = build_trusted_context_block(
        profile_summary=profile_summary,
        constraints=conv.constraints_json,
        current_state=conv.state.value,
        pending_approval_public=_public_pending_approval(pending),
        derived_preferences=derived_prefs,
    )
    llm_messages: list[LLMMessage] = [
        LLMMessage(role="system", content=GENIE_SYSTEM_PROMPT),
        LLMMessage(role="system", content=trusted_ctx),
    ]
    for row in history_rows:
        llm_messages.append(
            LLMMessage(
                role="user" if row.role == "user" else "assistant",
                content=row.content,
            )
        )

    total_prompt = 0
    total_comp = 0
    total_cost = 0.0
    tool_calls_made = 0
    seen_call_sigs: set[str] = set()
    final_text = ""

    # Track whether a single turn already consumed its approval grant (no multi-stage chaining!)
    turn_approval_consumed = False

    while True:
        elapsed = time.perf_counter() - turn_start
        if elapsed >= settings.agent_max_turn_seconds:
            final_text = (
                final_text
                or "I stopped processing because this request exceeded the time limit. "
                "No unauthorized order was placed."
            )
            yield _sse_event(
                "error",
                {"code": "TURN_TIMEOUT", "message": "Agent turn exceeded max execution time."},
            )
            break

        try:
            remaining = max(1.0, settings.agent_max_turn_seconds - elapsed)
            llm_resp = await asyncio.wait_for(
                provider.complete(messages=llm_messages, tools=tools),
                timeout=remaining,
            )
        except ProviderUnavailableError as exc:
            db.add(
                AgentUsageRecord(
                    conversation_id=conv.id,
                    user_id=user_id,
                    provider=provider.name,
                    model=provider.model,
                    prompt_tokens=0,
                    completion_tokens=0,
                    estimated_cost_usd=Decimal("0"),
                    latency_ms=int((time.perf_counter() - turn_start) * 1000),
                    status="unavailable",
                )
            )
            _transition_state(conv, AgentState.ERROR)
            await db.commit()
            yield _sse_event(
                "error",
                {
                    "code": "PROVIDER_UNAVAILABLE",
                    "message": exc.message,
                    "details": exc.details,
                },
            )
            yield _sse_event("done", {"status": "provider_unavailable", "state": conv.state.value})
            return
        except TimeoutError:
            yield _sse_event(
                "error",
                {"code": "PROVIDER_TIMEOUT", "message": "LLM provider timed out."},
            )
            final_text = "The AI model timed out. Your cart and orders remain unchanged."
            _transition_state(conv, AgentState.ERROR)
            break

        u = llm_resp.usage
        total_prompt += u.prompt_tokens
        total_comp += u.completion_tokens
        total_cost += u.estimated_cost_usd
        db.add(
            AgentUsageRecord(
                conversation_id=conv.id,
                user_id=user_id,
                provider=u.provider,
                model=u.model,
                prompt_tokens=u.prompt_tokens,
                completion_tokens=u.completion_tokens,
                estimated_cost_usd=Decimal(str(u.estimated_cost_usd)),
                latency_ms=u.latency_ms,
                status="ok",
            )
        )

        # If model proposed NO tool calls, finalize turn response
        if not llm_resp.tool_calls:
            final_text = llm_resp.text.strip() or "How else can I help with your order?"
            break

        # Append assistant tool-call message
        llm_messages.append(
            LLMMessage(role="assistant", content=llm_resp.text, tool_calls=llm_resp.tool_calls)
        )

        for tc in llm_resp.tool_calls:
            if tool_calls_made >= settings.agent_max_tool_calls_per_turn:
                yield _sse_event(
                    "policy_decision",
                    {"tool": tc.name, "decision": "DENY", "reason": "MAX_TOOL_CALLS_EXCEEDED"},
                )
                llm_messages.append(
                    LLMMessage(
                        role="tool",
                        tool_call_id=tc.call_id,
                        tool_name=tc.name,
                        content=json.dumps({"is_error": True, "error": "Max tool calls reached."}),
                    )
                )
                continue

            # Reject hallucinated / unknown tools deterministically
            if tc.name not in tool_names:
                yield _sse_event(
                    "policy_decision",
                    {"tool": tc.name, "decision": "DENY", "reason": "UNKNOWN_TOOL"},
                )
                llm_messages.append(
                    LLMMessage(
                        role="tool",
                        tool_call_id=tc.call_id,
                        tool_name=tc.name,
                        content=json.dumps(
                            {"is_error": True, "error": f"Tool '{tc.name}' does not exist."}
                        ),
                    )
                )
                continue

            # Repeated-action loop detection
            call_sig = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True)}"
            if call_sig in seen_call_sigs:
                yield _sse_event(
                    "policy_decision",
                    {"tool": tc.name, "decision": "DENY", "reason": "REPEATED_TOOL_CALL"},
                )
                llm_messages.append(
                    LLMMessage(
                        role="tool",
                        tool_call_id=tc.call_id,
                        tool_name=tc.name,
                        content=json.dumps(
                            {"is_error": True, "error": "Duplicate tool call skipped."}
                        ),
                    )
                )
                continue
            seen_call_sigs.add(call_sig)

            # Enforce explicit human-approval gates OUTSIDE the LLM!
            effective_approval = (
                ApprovalClassification.AMBIGUOUS if turn_approval_consumed else approval_class
            )
            allowed, auth_reason = is_tool_authorized(
                tool_name=tc.name,
                current_state=conv.state,
                user_approval=effective_approval,
                pending_approval=pending,
                has_preview_in_prior_turn=has_preview_in_prior_turn,
            )
            if not allowed:
                db.add(
                    ToolCallTrace(
                        conversation_id=conv.id,
                        message_id=user_msg_row.id,
                        user_id=user_id,
                        tool_name=tc.name,
                        sanitized_args_json=sanitize_for_trace(tc.arguments),
                        result_summary_json={"blocked": auth_reason},
                        policy_decision="DENY_APPROVAL_GATE",
                        error_code="APPROVAL_REQUIRED",
                        is_error=True,
                        duration_ms=0,
                    )
                )
                yield _sse_event(
                    "policy_decision",
                    {"tool": tc.name, "decision": "DENY", "reason": auth_reason},
                )
                llm_messages.append(
                    LLMMessage(
                        role="tool",
                        tool_call_id=tc.call_id,
                        tool_name=tc.name,
                        content=json.dumps(
                            {
                                "is_error": True,
                                "error": {"code": "APPROVAL_REQUIRED", "message": auth_reason},
                            }
                        ),
                    )
                )
                continue

            # Inject server-held secrets ONLY for controller-authorized approval calls
            exec_args = dict(tc.arguments)
            if tc.name == "authorize_budget_override" and pending:
                exec_args["confirmation_id"] = pending["confirmation_id"]
                exec_args["max_authorized_paise"] = int(pending["total_paise"])
                exec_args["explicit_acknowledgement"] = True
                turn_approval_consumed = True
            elif tc.name == "acknowledge_high_value" and pending:
                exec_args["confirmation_id"] = pending["confirmation_id"]
                exec_args["explicit_acknowledgement"] = True
                turn_approval_consumed = True
            elif tc.name == "place_order" and pending:
                exec_args["confirmation_id"] = pending["confirmation_id"]
                if pending.get("big_order_ack_token"):
                    exec_args["big_order_ack_token"] = pending["big_order_ack_token"]
                turn_approval_consumed = True

            # Preserve earlier search allergens if LLM forgot them
            if tc.name == "search_restaurants":
                extra = set(conv.constraints_json.get("extra_allergens") or [])
                cur_exc = set(exec_args.get("exclude_allergens") or [])
                if extra:
                    exec_args["exclude_allergens"] = sorted(extra | cur_exc)

            tool_calls_made += 1
            yield _sse_event(
                "tool_start",
                {"tool_name": tc.name, "arguments": sanitize_for_trace(exec_args)},
            )

            try:
                result_payload, is_err, dur_ms = await bridge.call_tool(
                    name=tc.name, arguments=exec_args
                )
            except Exception as exc:  # noqa: BLE001
                result_payload = {
                    "is_error": True,
                    "error": {"code": "MCP_CALL_ERROR", "message": type(exc).__name__},
                }
                is_err = True
                dur_ms = 0

            err_code = (
                result_payload.get("error", {}).get("code")
                if is_err and isinstance(result_payload.get("error"), dict)
                else None
            )
            db.add(
                ToolCallTrace(
                    conversation_id=conv.id,
                    message_id=user_msg_row.id,
                    user_id=user_id,
                    tool_name=tc.name,
                    sanitized_args_json=sanitize_for_trace(exec_args),
                    result_summary_json=sanitize_for_trace(result_payload),
                    policy_decision="DENY" if is_err else "ALLOW",
                    error_code=err_code,
                    is_error=is_err,
                    duration_ms=dur_ms,
                )
            )
            yield _sse_event(
                "tool_result",
                {
                    "tool_name": tc.name,
                    "is_error": is_err,
                    "error_code": err_code,
                    "duration_ms": dur_ms,
                    "summary": sanitize_for_trace(result_payload),
                },
            )

            # Update deterministic state machine & pending approval from real MCP responses
            if not is_err:
                if tc.name == "search_restaurants":
                    _transition_state(conv, AgentState.OPTIONS_PRESENTED)
                elif tc.name in CART_MUTATING_TOOLS:
                    pending = None
                    conv.pending_approval_json = None
                    has_preview_in_prior_turn = False
                    _transition_state(conv, AgentState.CART_EDITING)
                    yield _sse_event("cart_update", sanitize_for_trace(result_payload))
                elif tc.name == "preview_order":
                    pending = {
                        "confirmation_id": result_payload.get("confirmation_id"),
                        "cart_version": result_payload.get("cart_version"),
                        "restaurant_id": (result_payload.get("restaurant") or {}).get("id"),
                        "restaurant_name": (result_payload.get("restaurant") or {}).get("name"),
                        "total_paise": result_payload.get("total_paise"),
                        "eta_minutes": result_payload.get("eta_minutes"),
                        "items": result_payload.get("items", []),
                        "delivery_address": result_payload.get("delivery_address"),
                        "requires_budget_override": result_payload.get(
                            "requires_budget_override", False
                        ),
                        "budget_override_authorized": False,
                        "requires_big_order_ack": result_payload.get(
                            "requires_big_order_ack", False
                        ),
                        "big_order_acked": False,
                        "big_order_ack_token": None,
                    }
                    # Force next turn to supply NEW explicit user approval!
                    has_preview_in_prior_turn = False
                    next_state = _advance_pending_stage(pending)
                    conv.pending_approval_json = pending
                    _transition_state(conv, next_state)
                    yield _sse_event(
                        "confirmation_required",
                        {
                            "state": next_state.value,
                            "preview": _public_pending_approval(pending),
                        },
                    )
                elif tc.name == "authorize_budget_override" and pending:
                    pending["budget_override_authorized"] = True
                    next_state = _advance_pending_stage(pending)
                    conv.pending_approval_json = pending
                    _transition_state(conv, next_state)
                    yield _sse_event(
                        "confirmation_required",
                        {
                            "state": next_state.value,
                            "preview": _public_pending_approval(pending),
                        },
                    )
                elif tc.name == "acknowledge_high_value" and pending:
                    pending["big_order_acked"] = True
                    pending["big_order_ack_token"] = result_payload.get("big_order_ack_token")
                    next_state = _advance_pending_stage(pending)
                    conv.pending_approval_json = pending
                    _transition_state(conv, next_state)
                    yield _sse_event(
                        "confirmation_required",
                        {
                            "state": next_state.value,
                            "preview": _public_pending_approval(pending),
                        },
                    )
                elif tc.name == "place_order":
                    pending = None
                    conv.pending_approval_json = None
                    conv.last_order_id = UUID(str(result_payload["order_id"]))
                    _transition_state(conv, AgentState.ORDER_PLACED)
                    yield _sse_event("order_update", sanitize_for_trace(result_payload))
                elif tc.name == "track_order":
                    _transition_state(conv, AgentState.TRACKING)
                    yield _sse_event("order_update", sanitize_for_trace(result_payload))
                elif tc.name == "cancel_order":
                    _transition_state(conv, AgentState.CANCELLED)
                    yield _sse_event("order_update", sanitize_for_trace(result_payload))

            llm_messages.append(
                LLMMessage(
                    role="tool",
                    tool_call_id=tc.call_id,
                    tool_name=tc.name,
                    content=json.dumps(sanitize_for_trace(result_payload), default=str),
                )
            )

    # Persist assistant message & accumulated usage
    conv.total_prompt_tokens += total_prompt
    conv.total_completion_tokens += total_comp
    conv.total_estimated_cost_usd = Decimal(str(conv.total_estimated_cost_usd)) + Decimal(
        str(round(total_cost, 6))
    )
    conv.updated_at = utc_now()
    db.add(
        ConversationMessage(
            conversation_id=conv.id,
            role="assistant",
            content=final_text,
            language_hint=lang_hint,
        )
    )
    await db.commit()

    yield _sse_event("text_delta", {"text": final_text})
    yield _sse_event(
        "usage",
        {
            "provider": provider.name,
            "model": provider.model,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_comp,
            "estimated_cost_usd": round(total_cost, 6),
            "tool_calls": tool_calls_made,
            "turn_latency_ms": int((time.perf_counter() - turn_start) * 1000),
        },
    )
    yield _sse_event(
        "done",
        {
            "status": "ok",
            "conversation_id": str(conv.id),
            "state": conv.state.value,
            "pending_approval": _public_pending_approval(conv.pending_approval_json),
        },
    )
