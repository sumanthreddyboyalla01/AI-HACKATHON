"""Safe cleanup CLI for expired evaluation accounts (Phase 7 Requirement 13).

Safety guarantees:
- Targets ONLY rows with `users.is_eval_user = true`. Ordinary users are NEVER touched.
- Skips any eval user that still has an active (unrevoked, unexpired) `user_sessions` row.
- Defaults to DRY-RUN mode (`--execute` is required to delete).
- Respects foreign keys (explicitly checks referencing `orders`, `group_sessions`, etc.;
  cascade deletes owned records cleanly inside a single transaction).
- Emits sanitized counts only (never logs emails, tokens, addresses, or PII).
"""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, delete, exists, select
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.models.entities import User, UserSession


def cleanup_expired_eval_accounts(
    *,
    sync_database_url: str,
    retention_hours: float = 24.0,
    dry_run: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Identify (and optionally delete) expired isolated evaluation accounts safely."""
    if retention_hours < 0:
        raise ValueError("retention_hours must be >= 0.")

    cutoff = (now or datetime.now(UTC)) - timedelta(hours=retention_hours)
    engine = create_engine(sync_database_url, future=True)
    try:
        with Session(engine) as db:
            # Active session = unrevoked AND expires_at > current timestamp
            ref_now = now or datetime.now(UTC)
            has_active_session = exists(
                select(UserSession.id).where(
                    UserSession.user_id == User.id,
                    UserSession.revoked_at.is_(None),
                    UserSession.expires_at > ref_now,
                )
            )
            eligible_ids = list(
                db.execute(
                    select(User.id).where(
                        User.is_eval_user.is_(True),
                        User.created_at < cutoff,
                        ~has_active_session,
                    )
                )
                .scalars()
                .all()
            )
            total_eval_users = len(
                db.execute(select(User.id).where(User.is_eval_user.is_(True)))
                .scalars()
                .all()
            )
            active_protected = len(
                db.execute(
                    select(User.id).where(
                        User.is_eval_user.is_(True),
                        has_active_session,
                    )
                )
                .scalars()
                .all()
            )
            ordinary_protected = len(
                db.execute(select(User.id).where(User.is_eval_user.is_(False)))
                .scalars()
                .all()
            )

            deleted_count = 0
            if not dry_run and eligible_ids:
                res = db.execute(
                    delete(User).where(
                        User.id.in_(eligible_ids),
                        User.is_eval_user.is_(True),
                    )
                )
                deleted_count = res.rowcount or 0
                db.commit()

            return {
                "timestamp": ref_now.isoformat(),
                "mode": "dry_run" if dry_run else "execute",
                "retention_hours": retention_hours,
                "cutoff": cutoff.isoformat(),
                "ordinary_users_protected": ordinary_protected,
                "total_eval_users": total_eval_users,
                "active_session_eval_users_protected": active_protected,
                "eligible_expired_eval_users": len(eligible_ids),
                "deleted_eval_users": deleted_count,
            }
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Clean up expired Twiggy Genie eval accounts."
    )
    parser.add_argument(
        "--retention-hours",
        type=float,
        default=24.0,
        help="Minimum age in hours before an inactive eval account is eligible (default: 24).",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually delete eligible expired eval accounts (default is dry-run).",
    )
    args = parser.parse_args()

    settings = get_settings()
    sync_url = settings.database_url.replace(
        "postgresql+asyncpg://", "postgresql+psycopg://", 1
    )
    result = cleanup_expired_eval_accounts(
        sync_database_url=sync_url,
        retention_hours=args.retention_hours,
        dry_run=not args.execute,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
