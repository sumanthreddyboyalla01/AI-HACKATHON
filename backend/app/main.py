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
from starlette.routing import Match, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import auth, chat, commerce, context, eval_token, groups, health, profile, voice
from app.core.config import get_settings
from app.core.errors import CommerceError
from app.core.resilience import audit_response, install_access_filter
from app.db.session import dispose_engine, get_session_factory
from app.mcp_server.observability import mcp_metrics
from app.mcp_server.server import build_authenticated_mcp_asgi_app, mcp
from app.services.order_service import process_due_order_transitions


class _ExactPathASGIRoute(Route):
    """Serve an ASGI sub-app at an exact path (e.g. /mcp) with zero 307 redirects."""

    def __init__(self, path: str, asgi_app: ASGIApp, methods: list[str]) -> None:
        self._asgi_app = asgi_app
        super().__init__(path=path, endpoint=self._noop, methods=methods, include_in_schema=False)

    @staticmethod
    async def _noop() -> None:
        return None

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._asgi_app(scope, receive, send)

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        return super().matches(scope)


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
    """Start FastMCP session manager & restart-safe order simulator; clean up on exit."""
    settings = get_settings()
    stop_event = asyncio.Event()
    sim_task: asyncio.Task[None] | None = None
    async with mcp.session_manager.run():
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

    install_access_filter()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "Last-Event-ID",
            "Mcp-Session-Id",
            "MCP-Protocol-Version",
        ],
        expose_headers=["Mcp-Session-Id", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id
        response: Response = await call_next(request)
        audit_response(request.url.path, response.status_code)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if settings.app_env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if settings.app_env == "production":
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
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
    app.include_router(chat.router)
    app.include_router(voice.router)
    app.include_router(groups.router)
    app.include_router(context.router)

    @app.get("/health/mcp", tags=["health"])
    async def mcp_metrics_health() -> dict:
        """Sanitized MCP tool metrics (counts, error codes, latencies; zero secrets/PII)."""
        return {"endpoint": "/mcp", "transport": "streamable-http", "tools": mcp_metrics.snapshot()}

    # Mount authenticated official MCP Streamable HTTP server at EXACT `/mcp` (no 307 redirect!)
    mcp_asgi = build_authenticated_mcp_asgi_app()
    app.router.routes.append(
        _ExactPathASGIRoute("/mcp", mcp_asgi, methods=["GET", "POST", "DELETE"])
    )

    return app


app = create_app()
