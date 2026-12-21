"""Authenticated collaborative group ordering REST + SSE endpoints (Stage D)."""

import asyncio
import json
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_current_auth
from app.core.config import Settings, get_settings
from app.core.errors import CommerceError, ErrorCode
from app.core.policies import DietType, normalize_allergens
from app.db.session import get_db, get_session_factory
from app.models.entities import GroupEvent, GroupParticipant, GroupSessionStatus
from app.services import group_service

router = APIRouter(prefix="/api/groups", tags=["groups"])


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(..., min_length=2, max_length=120)
    budget_inr: int | None = Field(default=None, gt=0, le=500_000)
    restaurant_id: str | None = Field(default=None, pattern=r"^R\d{3}$")
    invite_ttl_minutes: int = Field(default=120, ge=5, le=1440)


class JoinGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    invite_token: str = Field(..., min_length=16, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=80)
    diet: DietType = DietType.VEG
    allergens: list[str] = Field(default_factory=list, max_length=20)

    def normalized_allergens(self) -> list[str]:
        return normalize_allergens(self.allergens)


class GroupContributionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    dish_id: str = Field(..., pattern=r"^D\d{4}$")
    quantity: int = Field(default=1, ge=1, le=50)


class GroupStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: GroupSessionStatus


class GroupBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_inr: int | None = Field(default=None, gt=0, le=500_000)


class GroupCheckoutPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address_id: UUID | None = None


class GroupCheckoutPlaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(..., min_length=16, max_length=96)
    big_order_ack_token: str | None = Field(default=None, min_length=16, max_length=128)


@router.get("")
async def list_groups(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    return await group_service.list_my_groups(db, user_id=auth.user_id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: CreateGroupRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.create_group_session(
        db,
        host_user_id=auth.user_id,
        title=payload.title,
        budget_inr=payload.budget_inr,
        restaurant_id=payload.restaurant_id,
        invite_ttl_minutes=payload.invite_ttl_minutes,
    )


@router.post("/join")
async def join_group(
    payload: JoinGroupRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.join_group_by_invite(
        db,
        invite_token=payload.invite_token,
        user_id=auth.user_id,
        display_name=payload.display_name,
        diet=payload.diet,
        allergens=payload.normalized_allergens(),
    )


@router.get("/{group_id}")
async def get_group(
    group_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.get_group_detail(db, group_id=group_id, viewer_user_id=auth.user_id)


@router.post("/{group_id}/invite/rotate")
async def rotate_invite(
    group_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.regenerate_invite(db, group_id=group_id, host_user_id=auth.user_id)


@router.post("/{group_id}/invite/revoke")
async def revoke_invite(
    group_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.revoke_invite(db, group_id=group_id, host_user_id=auth.user_id)


@router.post("/{group_id}/items")
async def add_group_item(
    group_id: UUID,
    payload: GroupContributionRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.add_or_update_contribution(
        db,
        group_id=group_id,
        user_id=auth.user_id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
    )


@router.delete("/{group_id}/items/{item_id}")
async def delete_group_item(
    group_id: UUID,
    item_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.remove_contribution(
        db, group_id=group_id, actor_user_id=auth.user_id, item_id=item_id
    )


@router.delete("/{group_id}/participants/{participant_id}")
async def remove_participant(
    group_id: UUID,
    participant_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.remove_participant(
        db, group_id=group_id, host_user_id=auth.user_id, participant_id=participant_id
    )


@router.patch("/{group_id}/status")
async def set_group_status(
    group_id: UUID,
    payload: GroupStatusRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.update_group_status(
        db, group_id=group_id, host_user_id=auth.user_id, status=payload.status
    )


@router.patch("/{group_id}/budget")
async def set_group_budget(
    group_id: UUID,
    payload: GroupBudgetRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await group_service.update_group_budget(
        db, group_id=group_id, host_user_id=auth.user_id, budget_inr=payload.budget_inr
    )


@router.post("/{group_id}/preview")
async def preview_group(
    group_id: UUID,
    payload: GroupCheckoutPreviewRequest | None = None,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    req = payload or GroupCheckoutPreviewRequest()
    return await group_service.preview_group_order(
        db,
        group_id=group_id,
        host_user_id=auth.user_id,
        settings=settings,
        address_id=req.address_id,
    )


@router.post("/{group_id}/place-order", status_code=status.HTTP_201_CREATED)
async def place_group(
    group_id: UUID,
    payload: GroupCheckoutPlaceRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    return await group_service.place_group_order(
        db,
        group_id=group_id,
        host_user_id=auth.user_id,
        confirmation_id=payload.confirmation_id,
        big_order_ack_token=payload.big_order_ack_token,
        settings=settings,
    )


@router.get("/{group_id}/events")
async def stream_group_events(
    group_id: UUID,
    request: Request,
    once: bool = Query(default=False),
    last_event_id_query: int | None = Query(default=None, alias="last_event_id", ge=0),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Real-time SSE updates strictly for active group participants."""
    member = (
        await db.execute(
            select(GroupParticipant).where(
                GroupParticipant.group_id == group_id,
                GroupParticipant.user_id == auth.user_id,
                GroupParticipant.removed_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise CommerceError(ErrorCode.FORBIDDEN, "Access denied to group events.", http_status=403)

    cursor = 0
    if last_event_id_header:
        try:
            cursor = max(0, int(last_event_id_header.strip()))
        except ValueError:
            cursor = 0
    elif last_event_id_query is not None:
        cursor = last_event_id_query

    async def gen() -> AsyncIterator[str]:
        nonlocal cursor
        factory = get_session_factory()
        idle = 0.0
        while True:
            if await request.is_disconnected():
                break
            async with factory() as s:
                still_member = (
                    await s.execute(
                        select(GroupParticipant.id).where(
                            GroupParticipant.group_id == group_id,
                            GroupParticipant.user_id == auth.user_id,
                            GroupParticipant.removed_at.is_(None),
                        )
                    )
                ).scalar_one_or_none()
                if still_member is None:
                    break
                rows = (
                    (
                        await s.execute(
                            select(GroupEvent)
                            .where(GroupEvent.group_id == group_id, GroupEvent.id > cursor)
                            .order_by(GroupEvent.id.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                for ev in rows:
                    cursor = ev.id
                    idle = 0.0
                    data = json.dumps(
                        {
                            "event_id": ev.id,
                            "group_id": str(group_id),
                            "event_type": ev.event_type,
                            "message": ev.message,
                            "version": ev.version,
                            "created_at": ev.created_at.isoformat(),
                        }
                    )
                    yield f"id: {ev.id}\nevent: group_update\ndata: {data}\n\n"
            if once:
                break
            await asyncio.sleep(1.0)
            idle += 1.0
            if idle >= 15.0:
                idle = 0.0
                yield ": heartbeat\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
