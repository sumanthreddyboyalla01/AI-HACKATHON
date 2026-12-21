"""Weather/time contextual recommendations & personalization controls (Stages E, F, G)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_current_auth
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.entities import Conversation, UserProfile
from app.services.context_service import get_contextual_recommendations, resolve_safe_timezone

router = APIRouter(prefix="/api", tags=["context"])


class PersonalizationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    personalization_enabled: bool | None = None
    timezone: str | None = Field(default=None, max_length=64)


@router.get("/context/recommendations")
async def contextual_recommendations(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return live Open-Meteo weather + timezone meal context + policy-safe open dishes."""
    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == auth.user_id))
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")
    return await get_contextual_recommendations(
        db,
        user_id=auth.user_id,
        city=profile.city,
        tz_name=profile.timezone,
        settings=settings,
    )


@router.put("/me/personalization")
async def update_personalization(
    payload: PersonalizationUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    profile = (
        await db.execute(
            select(UserProfile).where(UserProfile.user_id == auth.user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")
    if payload.personalization_enabled is not None:
        profile.personalization_enabled = payload.personalization_enabled
    if payload.timezone is not None:
        resolved_tz, _ = resolve_safe_timezone(payload.timezone)
        profile.timezone = resolved_tz
    await db.commit()
    return {
        "personalization_enabled": profile.personalization_enabled,
        "timezone": profile.timezone,
    }


@router.delete("/me/personalization/history")
async def clear_conversation_memory(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Clear conversation history & disable preference memory (keeps order audit intact)."""
    profile = (
        await db.execute(
            select(UserProfile).where(UserProfile.user_id == auth.user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if profile is not None:
        profile.personalization_enabled = False
    res = await db.execute(delete(Conversation).where(Conversation.user_id == auth.user_id))
    await db.commit()
    return {
        "cleared_conversations": res.rowcount or 0,
        "personalization_enabled": False,
    }
