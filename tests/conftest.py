"""Shared pytest fixtures wired to a real isolated PostgreSQL test database."""

import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND_DIR = _REPO_ROOT / "backend"
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
for _p in (str(_BACKEND_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.core.config import get_settings
from app.core.rate_limit import rate_limiter
from app.db.session import dispose_engine, get_session_factory
from app.main import create_app
from seed_dataset import seed_database

# Point app strictly at TEST_DATABASE_URL before creating any engines/settings cache
_base_settings = get_settings()
TEST_DB_URL = _base_settings.test_database_url
if not TEST_DB_URL:
    raise RuntimeError(
        "TEST_DATABASE_URL must be configured in .env for real-PostgreSQL tests."
    )
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["APP_ENV"] = "testing"
get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def migrate_and_seed_test_db() -> None:
    """Apply Alembic migrations from scratch and seed real PostgreSQL test DB once."""
    sync_url = TEST_DB_URL.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    os.environ["ALEMBIC_DATABASE_URL"] = sync_url

    alembic_cfg = Config(str(_REPO_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(_REPO_ROOT / "migrations"))
    command.upgrade(alembic_cfg, "head")

    settings = get_settings()
    seed_database(
        sync_database_url=sync_url,
        dataset_dir=settings.resolved_dataset_dir,
        verify_checksums=True,
    )


def _truncate_mutable_tables() -> None:
    """Truncate mutable tables via short-lived sync connection (avoids asyncpg loop/lock hangs)."""
    sync_url = TEST_DB_URL.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    engine = create_engine(sync_url, future=True)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE group_events, group_cart_items, group_participants, "
                    "group_sessions, agent_usage_records, tool_call_traces, "
                    "conversation_messages, conversations, audit_logs, order_events, order_items, "
                    "orders, order_confirmations, cart_items, carts, user_sessions, "
                    "user_addresses, user_profiles, users RESTART IDENTITY CASCADE"
                )
            )
    finally:
        engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def clean_user_state() -> AsyncIterator[None]:
    """Reset rate limiter and clear mutable user/order tables before each test."""
    rate_limiter.reset()
    await dispose_engine()
    _truncate_mutable_tables()
    yield
    await dispose_engine()


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Provide an AsyncSession connected to the real PostgreSQL test DB."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """Provide an httpx AsyncClient wired to the real FastAPI app and PostgreSQL."""
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
