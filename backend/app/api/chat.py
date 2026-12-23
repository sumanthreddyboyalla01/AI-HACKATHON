"""Authenticated streaming Genie chat API, conversation history & derived preferences."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.memory import derive_user_order_preferences
from app.agent.orchestrator import _public_pending_approval, run_chat_turn_stream
from app.api.deps import AuthContext, enforce_rate_limit, get_current_auth
from app.core.config import Settings, get_settings
from app.core.resilience import check_budget
from app.db.session import get_db
from app.models.entities import Conversation, ConversationMessage, ToolCallTrace

router = APIRouter(prefix="/api", tags=["agent"])


class ChatStreamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    client_message_id: str | None = Field(default=None, min_length=1, max_length=96)


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatStreamRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Stream structured Genie SSE events using real MCP tools and verified user JWT."""
    enforce_rate_limit(
        request,
        bucket=f"chat:{auth.user_id}",
        limit=settings.rate_limit_chat_per_minute,
        settings=settings,
    )
    await check_budget(db, auth.user_id, settings)
    auth_header = request.headers.get("Authorization", "")
    raw_token = auth_header.split(" ", 1)[1].strip() if " " in auth_header else ""

    async def _gen():
        async for chunk in run_chat_turn_stream(
            db=db,
            user_id=auth.user_id,
            bearer_token=raw_token,
            user_message=payload.message,
            conversation_id=payload.conversation_id,
            client_message_id=payload.client_message_id,
            settings=settings,
        ):
            if await request.is_disconnected():
                break
            yield chunk

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations")
async def list_conversations(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = (
        (
            await db.execute(
                select(Conversation)
                .where(Conversation.user_id == auth.user_id)
                .order_by(Conversation.updated_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(c.id),
            "title": c.title,
            "state": c.state.value,
            "version": c.version,
            "total_prompt_tokens": c.total_prompt_tokens,
            "total_completion_tokens": c.total_completion_tokens,
            "total_estimated_cost_usd": float(c.total_estimated_cost_usd),
            "updated_at": c.updated_at.isoformat(),
        }
        for c in rows
    ]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == auth.user_id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")

    messages = (
        (
            await db.execute(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conv.id)
                .order_by(ConversationMessage.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    traces = (
        (
            await db.execute(
                select(ToolCallTrace)
                .where(
                    ToolCallTrace.conversation_id == conv.id, ToolCallTrace.user_id == auth.user_id
                )
                .order_by(ToolCallTrace.id.asc())
            )
        )
        .scalars()
        .all()
    )

    return {
        "id": str(conv.id),
        "title": conv.title,
        "state": conv.state.value,
        "version": conv.version,
        "constraints": conv.constraints_json,
        "pending_approval": _public_pending_approval(conv.pending_approval_json),
        "last_order_id": str(conv.last_order_id) if conv.last_order_id else None,
        "usage": {
            "prompt_tokens": conv.total_prompt_tokens,
            "completion_tokens": conv.total_completion_tokens,
            "estimated_cost_usd": float(conv.total_estimated_cost_usd),
        },
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "language_hint": m.language_hint,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
        "tool_traces": [
            {
                "id": t.id,
                "tool_name": t.tool_name,
                "arguments": t.sanitized_args_json,
                "result_summary": t.result_summary_json,
                "policy_decision": t.policy_decision,
                "error_code": t.error_code,
                "is_error": t.is_error,
                "duration_ms": t.duration_ms,
                "created_at": t.created_at.isoformat(),
            }
            for t in traces
        ],
    }


@router.get("/me/preferences/derived")
async def get_derived_preferences(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return preference memory derived strictly from user's authorized past orders."""
    return await derive_user_order_preferences(db, user_id=auth.user_id)
