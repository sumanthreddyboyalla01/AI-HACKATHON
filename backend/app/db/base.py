"""SQLAlchemy declarative base and UTC timestamp utilities."""

from datetime import UTC, datetime

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared ORM declarative base for all Twiggy Genie tables."""


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(UTC)
