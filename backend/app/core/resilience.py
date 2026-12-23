"""Daily chat admission checks and fixed-field operational events."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.core.config import Settings

log = logging.getLogger("uvicorn.error")
AUTH_PATHS = {"/api/auth/" + key: key for key in ("signup", "login", "refresh", "logout")}


class SafeAccess(logging.Filter):
    """Keep HTTP status only. Drop malformed access log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5 or type(args[4]) is not int:
            return False
        record.args = ("-", "HTTP", "/[redacted]", "-", args[4])
        record.msg = '%s - "%s %s HTTP/%s" %d'
        return True


def install_access_filter() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SafeAccess) for f in access.filters):
        access.addFilter(SafeAccess())


def audit_response(path: str, status: int) -> None:
    action = AUTH_PATHS.get(path)
    if action or status in (401, 403, 429):
        log.log(
            logging.WARNING if status >= 400 else logging.INFO,
            "security_event action=%s status=%d event_id=%s",
            action or "access",
            status,
            uuid4(),
        )


async def check_budget(db: AsyncSession, user_id: UUID, settings: Settings) -> None:
    token_limit = settings.chat_daily_user_tokens
    cost_limit = settings.chat_daily_cost_cents
    if not (token_limit or cost_limit):
        return
    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    result = await db.execute(
        text("""
        SELECT COALESCE(SUM(CASE WHEN user_id = :uid
                   THEN prompt_tokens + completion_tokens ELSE 0 END),0),
               COALESCE(SUM(estimated_cost_usd),0)
        FROM agent_usage_records
        WHERE created_at >= :start AND created_at < :end
          AND (:global_cost OR user_id = :uid)
        """),
        {"uid": user_id, "start": start, "end": end, "global_cost": bool(cost_limit)},
    )
    tokens, cost = result.one()
    cents = Decimal(str(cost)) * 100
    if cost_limit and cents * 5 >= cost_limit * 4:
        log.warning("chat_budget scope=global threshold_pct=%d", 100 if cents >= cost_limit else 80)
    if (token_limit and tokens >= token_limit) or (cost_limit and cents >= cost_limit):
        raise HTTPException(
            status_code=429,
            detail="Daily chat allowance reached",
            headers={"Retry-After": str(int((end - now).total_seconds()) + 1)},
        )
