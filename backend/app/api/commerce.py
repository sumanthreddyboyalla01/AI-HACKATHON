"""REST Commerce API & authenticated SSE tracking (shares pure service layer with MCP)."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_current_auth, get_request_id
from app.core.config import Settings, get_settings
from app.core.errors import CommerceError, ErrorCode
from app.core.policies import DietType
from app.db.session import get_db, get_session_factory
from app.models.entities import Order, OrderEvent, OrderStatus
from app.schemas.commerce import (
    AcknowledgeHighValueRequest,
    AcknowledgeHighValueResponse,
    AddToCartRequest,
    AuthorizeBudgetOverrideRequest,
    AuthorizeBudgetOverrideResponse,
    CancelOrderRequest,
    CartViewResponse,
    GetMenuResponse,
    OrderResponse,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
    SearchRestaurantsRequest,
    SearchRestaurantsResponse,
    SubstituteCartRequest,
    UpdateCartItemRequest,
)
from app.services import cart_service, catalog_service, order_service

router = APIRouter(prefix="/api", tags=["commerce"])

TERMINAL_STATUSES = {OrderStatus.DELIVERED, OrderStatus.CANCELLED}


# ---------------------------------------------------------------------------
# 1. Restaurants & Menus
# ---------------------------------------------------------------------------
@router.get("/restaurants", response_model=SearchRestaurantsResponse)
async def search_restaurants_get(
    query: str | None = Query(default=None, max_length=100),
    city: str | None = Query(default=None, max_length=64),
    cuisine: str | None = Query(default=None, max_length=64),
    diet: DietType | None = Query(default=None),
    exclude_allergens: list[str] = Query(default=[]),
    min_price_inr: int | None = Query(default=None, ge=0, le=100_000),
    max_price_inr: int | None = Query(default=None, gt=0, le=100_000),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=300),
    min_spice_level: int | None = Query(default=None, ge=0, le=5),
    max_spice_level: int | None = Query(default=None, ge=0, le=5),
    price_band: int | None = Query(default=None, ge=1, le=4),
    open_only: bool = Query(default=False),
    address_id: UUID | None = Query(default=None),
    sort_by: Literal["rating", "eta", "price", "distance"] = Query(default="rating"),
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=1000),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SearchRestaurantsResponse:
    params = SearchRestaurantsRequest(
        query=query,
        city=city,
        cuisine=cuisine,
        diet=diet,
        exclude_allergens=exclude_allergens,
        min_price_inr=min_price_inr,
        max_price_inr=max_price_inr,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice_level=min_spice_level,
        max_spice_level=max_spice_level,
        price_band=price_band,
        open_only=open_only,
        address_id=address_id,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    return await catalog_service.search_restaurants(
        db, user_id=auth.user_id, params=params, settings=settings
    )


@router.post("/restaurants/search", response_model=SearchRestaurantsResponse)
async def search_restaurants_post(
    payload: SearchRestaurantsRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SearchRestaurantsResponse:
    return await catalog_service.search_restaurants(
        db, user_id=auth.user_id, params=payload, settings=settings
    )


@router.get("/restaurants/{restaurant_id}/menu", response_model=GetMenuResponse)
async def get_menu(
    restaurant_id: str,
    safe_only: bool = Query(default=False),
    query: str | None = Query(default=None, max_length=100),
    max_price_inr: int | None = Query(default=None, gt=0, le=100_000),
    min_spice_level: int | None = Query(default=None, ge=0, le=5),
    max_spice_level: int | None = Query(default=None, ge=0, le=5),
    address_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> GetMenuResponse:
    return await catalog_service.get_menu(
        db,
        user_id=auth.user_id,
        restaurant_id=restaurant_id,
        safe_only=safe_only,
        query=query,
        max_price_inr=max_price_inr,
        min_spice_level=min_spice_level,
        max_spice_level=max_spice_level,
        address_id=address_id,
    )


# ---------------------------------------------------------------------------
# 2. Cart Management
# ---------------------------------------------------------------------------
@router.get("/cart", response_model=CartViewResponse)
async def view_cart(
    address_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CartViewResponse:
    return await cart_service.view_cart(
        db, user_id=auth.user_id, settings=settings, address_id=address_id
    )


@router.post("/cart/items", response_model=CartViewResponse)
async def add_to_cart(
    payload: AddToCartRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CartViewResponse:
    return await cart_service.add_to_cart(
        db,
        user_id=auth.user_id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        replace_cart=payload.replace_cart,
        settings=settings,
        request_id=get_request_id(request),
    )


@router.patch("/cart/items/{dish_id}", response_model=CartViewResponse)
async def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CartViewResponse:
    return await cart_service.update_cart_item(
        db,
        user_id=auth.user_id,
        dish_id=dish_id,
        quantity=payload.quantity,
        settings=settings,
        request_id=get_request_id(request),
    )


@router.delete("/cart/items/{dish_id}", response_model=CartViewResponse)
async def remove_cart_item(
    dish_id: str,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CartViewResponse:
    return await cart_service.remove_cart_item(
        db,
        user_id=auth.user_id,
        dish_id=dish_id,
        settings=settings,
        request_id=get_request_id(request),
    )


@router.delete("/cart", response_model=CartViewResponse)
async def clear_cart(
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CartViewResponse:
    return await cart_service.clear_cart(
        db,
        user_id=auth.user_id,
        settings=settings,
        request_id=get_request_id(request),
    )


@router.post("/cart/substitute", response_model=CartViewResponse)
async def substitute_cart_item(
    payload: SubstituteCartRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CartViewResponse:
    return await cart_service.substitute_cart_item(
        db,
        user_id=auth.user_id,
        old_dish_id=payload.old_dish_id,
        new_dish_id=payload.new_dish_id,
        quantity=payload.quantity,
        settings=settings,
        request_id=get_request_id(request),
    )


# ---------------------------------------------------------------------------
# 3. Preview, Authorizations, Order Placement & Lifecycle
# ---------------------------------------------------------------------------
@router.post("/orders/preview", response_model=PreviewOrderResponse)
async def preview_order(
    payload: PreviewOrderRequest | None = None,
    request: Request = None,  # type: ignore[assignment]
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PreviewOrderResponse:
    req = payload or PreviewOrderRequest()
    return await order_service.preview_order(
        db,
        user_id=auth.user_id,
        settings=settings,
        address_id=req.address_id,
        per_order_budget_inr=req.per_order_budget_inr,
        request_id=get_request_id(request) if request is not None else "internal",
    )


@router.post("/orders/authorize-budget-override", response_model=AuthorizeBudgetOverrideResponse)
async def authorize_budget_override(
    payload: AuthorizeBudgetOverrideRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AuthorizeBudgetOverrideResponse:
    return await order_service.authorize_budget_override(
        db,
        user_id=auth.user_id,
        confirmation_id=payload.confirmation_id,
        max_authorized_paise=payload.max_authorized_paise,
        request_id=get_request_id(request),
    )


@router.post("/orders/acknowledge-high-value", response_model=AcknowledgeHighValueResponse)
async def acknowledge_high_value(
    payload: AcknowledgeHighValueRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AcknowledgeHighValueResponse:
    return await order_service.acknowledge_high_value(
        db,
        user_id=auth.user_id,
        confirmation_id=payload.confirmation_id,
        request_id=get_request_id(request),
    )


@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
async def place_order(
    payload: PlaceOrderRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OrderResponse:
    return await order_service.place_order(
        db,
        user_id=auth.user_id,
        confirmation_id=payload.confirmation_id,
        big_order_ack_token=payload.big_order_ack_token,
        settings=settings,
        request_id=get_request_id(request),
    )


@router.get("/orders", response_model=list[OrderResponse])
async def list_orders(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=1000),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[OrderResponse]:
    return await order_service.list_orders(db, user_id=auth.user_id, limit=limit, offset=offset)


@router.get("/orders/{order_id}", response_model=OrderResponse)
async def track_order(
    order_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    return await order_service.track_order(db, user_id=auth.user_id, order_id=order_id)


@router.post("/orders/{order_id}/cancel", response_model=OrderResponse)
async def cancel_order(
    order_id: UUID,
    payload: CancelOrderRequest | None = None,
    request: Request = None,  # type: ignore[assignment]
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    req = payload or CancelOrderRequest()
    return await order_service.cancel_order(
        db,
        user_id=auth.user_id,
        order_id=order_id,
        reason=req.reason,
        request_id=get_request_id(request) if request is not None else "internal",
    )


# ---------------------------------------------------------------------------
# 4. Authenticated Live Order Tracking SSE (Last-Event-ID replay + heartbeat)
# ---------------------------------------------------------------------------
def _parse_last_event_id(header_val: str | None, query_val: int | None) -> int:
    if header_val is not None:
        try:
            parsed = int(header_val.strip())
            if parsed >= 0:
                return parsed
        except ValueError:
            pass
    if query_val is not None and query_val >= 0:
        return query_val
    return 0


@router.get("/orders/{order_id}/events")
async def stream_order_events(
    order_id: UUID,
    request: Request,
    once: bool = Query(default=False, description="Close stream after sending current events."),
    last_event_id_query: int | None = Query(default=None, alias="last_event_id", ge=0),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Stream persisted order lifecycle events via SSE strictly to the order owner."""
    order = (
        await db.execute(select(Order).where(Order.id == order_id, Order.user_id == auth.user_id))
    ).scalar_one_or_none()
    if order is None:
        raise CommerceError(ErrorCode.NOT_FOUND, "Order not found.", http_status=404)

    cursor = _parse_last_event_id(last_event_id_header, last_event_id_query)
    heartbeat_interval = float(settings.sse_heartbeat_seconds)
    poll_interval = 1.0

    async def event_generator() -> AsyncIterator[str]:
        nonlocal cursor
        seen_ids: set[int] = set()
        idle_elapsed = 0.0
        factory = get_session_factory()

        while True:
            if await request.is_disconnected():
                break

            async with factory() as s:
                cur_order = (
                    await s.execute(
                        select(Order).where(Order.id == order_id, Order.user_id == auth.user_id)
                    )
                ).scalar_one_or_none()
                if cur_order is None:
                    break

                events = (
                    (
                        await s.execute(
                            select(OrderEvent)
                            .where(OrderEvent.order_id == order_id, OrderEvent.id > cursor)
                            .order_by(OrderEvent.id.asc())
                        )
                    )
                    .scalars()
                    .all()
                )

                for ev in events:
                    if ev.id in seen_ids:
                        continue
                    seen_ids.add(ev.id)
                    cursor = ev.id
                    idle_elapsed = 0.0
                    data = json.dumps(
                        {
                            "event_id": ev.id,
                            "order_id": str(order_id),
                            "status": ev.status.value,
                            "message": ev.message,
                            "actor": ev.actor,
                            "simulated": True,
                            "created_at": ev.created_at.isoformat(),
                        }
                    )
                    yield f"id: {ev.id}\nevent: order_status\ndata: {data}\n\n"

                if once or cur_order.status in TERMINAL_STATUSES:
                    break

            await asyncio.sleep(poll_interval)
            idle_elapsed += poll_interval
            if idle_elapsed >= heartbeat_interval:
                idle_elapsed = 0.0
                yield ": heartbeat\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
