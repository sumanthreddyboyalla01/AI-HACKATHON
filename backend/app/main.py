"""FastAPI application entrypoint for Twiggy Genie (Phase 2)."""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import auth, commerce, eval_token, health, profile
from app.core.config import get_settings
from app.core.errors import CommerceError
from app.db.session import dispose_engine, get_session_factory
from app.services.order_service import process_due_order_transitions

logger = logging.getLogger(__name__)


async def _order_simulator_loop(stop_event: asyncio.Event, step_seconds: int) -> None:
    """Restart-safe periodic worker advancing orders whose next_transition_at <= NOW()."""
    while not stop_event.is_set():
        try:
            factory = get_session_factory()
            async with factory() as session:
                await process_due_order_transitions(session, step_seconds=step_seconds)
        except Exception as exc:  # noqa: BLE001 — keep simulator alive across transient DB blips
            logger.warning("Order simulator tick error: %s", type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=2.0)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate critical settings, start restart-safe order simulator, and clean up on exit."""
    settings = get_settings()
    stop_event = asyncio.Event()
    sim_task: asyncio.Task[None] | None = None
    if settings.order_sim_enabled:
        sim_task = asyncio.create_task(
            _order_simulator_loop(stop_event, settings.order_sim_step_seconds)
        )
    try:
        yield
    finally:
        stop_event.set()
        if sim_task is not None:
            sim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sim_task
        await dispose_engine()


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Twiggy Genie — Phase 2 Commerce API, Deterministic Policy Engine & Live SSE.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Last-Event-ID"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id
        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.exception_handler(CommerceError)
    async def commerce_error_handler(_request: Request, exc: CommerceError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"is_error": True, "error": exc.to_payload()},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, _exc: Exception) -> JSONResponse:
        req_id = getattr(request.state, "request_id", "unknown")
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error.", "request_id": req_id},
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(eval_token.router)
    app.include_router(commerce.router)

    return app


app = create_app()
