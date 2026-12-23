import logging
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from app.core.resilience import SafeAccess, audit_response, check_budget
from fastapi import HTTPException


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tokens", "cost", "block", "warn"),
    [
        (99, "0.79", False, False),
        (99, "0.80", False, True),
        (100, "0", True, False),
        (1, "1.00", True, True),
    ],
)
async def test_budget(tokens, cost, block, warn, monkeypatch):
    result = Mock()
    result.one.return_value = (tokens, Decimal(cost))
    db = SimpleNamespace(execute=AsyncMock(return_value=result))
    log = Mock()
    monkeypatch.setattr("app.core.resilience.log", log)
    uid = uuid4()
    settings = SimpleNamespace(chat_daily_user_tokens=100, chat_daily_cost_cents=100)
    if block:
        with pytest.raises(HTTPException) as exc:
            await check_budget(db, uid, settings)
        assert exc.value.status_code == 429
        assert 0 < int(exc.value.headers["Retry-After"]) <= 86401
    else:
        await check_budget(db, uid, settings)
    args = db.execute.await_args.args[1]
    assert args["uid"] == uid and (args["end"] - args["start"]).days == 1
    assert log.warning.called == warn


@pytest.mark.asyncio
async def test_disabled():
    await check_budget(
        None,
        uuid4(),
        SimpleNamespace(chat_daily_user_tokens=0, chat_daily_cost_cents=0),
    )


def test_access_filter():
    rec = logging.LogRecord(
        "test", 20, "", 1, "raw", ("private", "GET", "/?private", "1.1", 403), None
    )
    assert SafeAccess().filter(rec)
    assert "private" not in rec.getMessage()
    assert "403" in rec.getMessage()
    rec.args = ()
    assert not SafeAccess().filter(rec)


def test_audit(monkeypatch):
    log = Mock()
    monkeypatch.setattr("app.core.resilience.log", log)
    audit_response("/api/auth/login", 200)
    audit_response("/private", 403)
    audit_response("/private", 200)
    assert log.log.call_count == 2
    assert "private" not in str(log.log.call_args_list)


@pytest.mark.asyncio
async def test_daily_query_scope():
    import sqlite3
    from datetime import timedelta

    class Query:
        async def execute(self, statement, params):
            start = params["start"]
            with sqlite3.connect(":memory:") as conn:
                conn.execute(
                    "CREATE TABLE agent_usage_records(user_id,created_at,"
                    "prompt_tokens,completion_tokens,estimated_cost_usd)"
                )
                rows = [
                    ("alice", start, 20, 10, 0.25),
                    ("bob", start, 80, 35, 0.75),
                    ("alice", start - timedelta(seconds=1), 100, 100, 5),
                    ("alice", params["end"], 100, 100, 5),
                ]
                conn.executemany(
                    "INSERT INTO agent_usage_records VALUES (?,?,?,?,?)",
                    [(u, t.isoformat(), p, c, v) for u, t, p, c, v in rows],
                )
                params.update(start=start.isoformat(), end=params["end"].isoformat())
                result = Mock()
                result.one.return_value = conn.execute(
                    str(statement), params
                ).fetchone()
                return result

    cfg = SimpleNamespace(chat_daily_user_tokens=31, chat_daily_cost_cents=101)
    await check_budget(Query(), "alice", cfg)
    cfg.chat_daily_cost_cents = 100
    with pytest.raises(HTTPException):
        await check_budget(Query(), "alice", cfg)
    cfg.chat_daily_cost_cents = 0
    with pytest.raises(HTTPException):
        await check_budget(Query(), "bob", cfg)
