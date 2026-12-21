"""Audit log persistence helper."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import AuditLog


async def record_audit_event(
    db: AsyncSession,
    *,
    request_id: str,
    action: str,
    outcome: str,
    user_id: UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    reason_code: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Queue an append-only audit log entry within the caller's transaction."""
    db.add(
        AuditLog(
            request_id=request_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            reason_code=reason_code,
            details=details or {},
        )
    )
