"""10-way concurrent checkout, TOCTOU races, order lifecycle & SSE replay tests."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from app.core.errors import CommerceError, ErrorCode
from app.db.session import get_session_factory
from app.models.entities import Order, OrderEvent, OrderStatus, Restaurant
from app.services.order_service import (
    advance_order_status,
    process_due_order_transitions,
)
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _prepare_preview(
    client: AsyncClient, *, diet: str = "veg"
) -> tuple[dict[str, str], str]:
    tok = (
        await client.post(
            "/api/eval/token", json={"diet": diet, "allergens": [], "city": "Bengaluru"}
        )
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}
    add = await client.post(
        "/api/cart/items", headers=headers, json={"dish_id": "D0001"}
    )
    assert add.status_code == 200
    prev = await client.post("/api/orders/preview", headers=headers)
    assert prev.status_code == 200
    return headers, prev.json()["confirmation_id"]


@pytest.mark.asyncio
async def test_ten_way_concurrent_place_order_creates_exactly_one_order(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers, cid = await _prepare_preview(client)

    results = await asyncio.gather(
        *[
            client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
            for _ in range(10)
        ]
    )
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1, f"Expected exactly 1 winner, got {codes}"
    assert codes.count(409) == 9, f"Expected 9 rejections, got {codes}"

    order_count = await db_session.scalar(select(func.count()).select_from(Order))
    assert order_count == 1


@pytest.mark.asyncio
async def test_toctou_concurrent_cart_edit_and_checkout(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers, cid = await _prepare_preview(client)

    place_task = client.post(
        "/api/orders", headers=headers, json={"confirmation_id": cid}
    )
    edit_task = client.patch(
        "/api/cart/items/D0001", headers=headers, json={"quantity": 3}
    )
    place_res, edit_res = await asyncio.gather(place_task, edit_task)

    # Either checkout won BEFORE edit (1 order with qty=1) OR edit invalidated checkout (0 orders)
    assert edit_res.status_code in (200, 404)
    if place_res.status_code == 201:
        assert (
            place_res.json()["total_paise"] == 34300
        )  # strictly qty=1 matching preview!
    else:
        assert place_res.status_code == 409
        assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0


@pytest.mark.asyncio
async def test_toctou_concurrent_profile_update_and_checkout(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers, cid = await _prepare_preview(client, diet="veg")
    # Update diet to 'jain' (D0001 Mysore Masala Dosa is NOT jain_friendly!)
    place_res, prof_res = await asyncio.gather(
        client.post("/api/orders", headers=headers, json={"confirmation_id": cid}),
        client.put("/api/me/profile", headers=headers, json={"diet": "jain"}),
    )
    assert prof_res.status_code == 200
    assert place_res.status_code in (201, 409)
    # No order may violate invariant: if blocked, 0 orders created
    if place_res.status_code == 409:
        assert (await db_session.scalar(select(func.count()).select_from(Order))) == 0


@pytest.mark.asyncio
async def test_toctou_concurrent_restaurant_closure_and_checkout(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers, cid = await _prepare_preview(client)

    async def _close_rest() -> None:
        factory = get_session_factory()
        async with factory() as s:
            r = await s.get(Restaurant, "R001")
            r.is_open = False
            await s.commit()

    try:
        place_res, _ = await asyncio.gather(
            client.post("/api/orders", headers=headers, json={"confirmation_id": cid}),
            _close_rest(),
        )
        assert place_res.status_code in (201, 409)
    finally:
        r = await db_session.get(Restaurant, "R001")
        r.is_open = True
        await db_session.commit()


@pytest.mark.asyncio
async def test_order_lifecycle_simulator_illegal_transitions_cancel_cutoff_and_sse(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers_a, cid = await _prepare_preview(client)
    headers_b, _ = await _prepare_preview(client)

    placed = await client.post(
        "/api/orders", headers=headers_a, json={"confirmation_id": cid}
    )
    assert placed.status_code == 201
    order_id = UUID(placed.json()["order_id"])
    assert placed.json()["status"] == "placed"
    assert placed.json()["tracking_simulated"] is True

    # Cross-user track, cancel, and SSE MUST return 404
    assert (
        await client.get(f"/api/orders/{order_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(f"/api/orders/{order_id}/cancel", headers=headers_b)
    ).status_code == 404
    assert (
        await client.get(f"/api/orders/{order_id}/events?once=true", headers=headers_b)
    ).status_code == 404

    # Illegal transition (skipping straight to DELIVERED) rejected
    with pytest.raises(CommerceError) as exc:
        await advance_order_status(
            db_session, order_id=order_id, target_status=OrderStatus.DELIVERED
        )
    assert exc.value.code == ErrorCode.ILLEGAL_STATE_TRANSITION

    # Restart-safe simulator advances PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    for expected in (
        OrderStatus.ACCEPTED,
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
    ):
        o_db = await db_session.get(Order, order_id)
        o_db.next_transition_at = datetime.now(UTC) - timedelta(seconds=1)
        await db_session.commit()
        advanced = await process_due_order_transitions(db_session, step_seconds=15)
        assert advanced == 1
        await db_session.refresh(o_db)
        assert o_db.status == expected

    # Duplicate event for already-recorded status rejected by state machine / DB UNIQUE
    with pytest.raises(CommerceError):
        await advance_order_status(
            db_session, order_id=order_id, target_status=OrderStatus.PREPARING
        )

    # Cancel after OUT_FOR_DELIVERY rejected!
    late_cancel = await client.post(f"/api/orders/{order_id}/cancel", headers=headers_a)
    assert late_cancel.status_code == 409
    assert late_cancel.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"

    # Advance to DELIVERED
    o_db = await db_session.get(Order, order_id)
    o_db.next_transition_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert await process_due_order_transitions(db_session, step_seconds=15) == 1

    # SSE full replay check (once=true closes cleanly after sending persisted events)
    sse_full = await client.get(
        f"/api/orders/{order_id}/events?once=true", headers=headers_a
    )
    assert sse_full.status_code == 200
    assert "text/event-stream" in sse_full.headers["content-type"]
    events_in_stream = [
        line for line in sse_full.text.splitlines() if line.startswith("data: ")
    ]
    assert (
        len(events_in_stream) == 5
    )  # placed, accepted, preparing, out_for_delivery, delivered

    # Last-Event-ID replay skips already-seen events!
    all_ev_ids = (
        (
            await db_session.execute(
                select(OrderEvent.id)
                .where(OrderEvent.order_id == order_id)
                .order_by(OrderEvent.id.asc())
            )
        )
        .scalars()
        .all()
    )
    sse_replay = await client.get(
        f"/api/orders/{order_id}/events?once=true",
        headers={**headers_a, "Last-Event-ID": str(all_ev_ids[2])},
    )
    replay_lines = [
        line for line in sse_replay.text.splitlines() if line.startswith("data: ")
    ]
    assert len(replay_lines) == 2  # only out_for_delivery & delivered!


@pytest.mark.asyncio
async def test_cancel_allowed_before_out_for_delivery(client: AsyncClient) -> None:
    headers, cid = await _prepare_preview(client)
    order_id = (
        await client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
    ).json()["order_id"]

    cancelled = await client.post(
        f"/api/orders/{order_id}/cancel",
        headers=headers,
        json={"reason": "Ordered wrong spice level"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancellable"] is False

    # Double cancel rejected
    again = await client.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert again.status_code == 409
