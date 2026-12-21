"""Real official MCP SDK client bridge used by Genie (ZERO direct DB/commerce bypass)."""

import json
import time
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app.agent.types import ToolDefinition

# Sensitive keys redacted from every trace, SSE event, and summary sent outward
_REDACT_KEYS = frozenset(
    {
        "authorization",
        "token",
        "access_token",
        "refresh_token",
        "confirmation_id",
        "big_order_ack_token",
        "password",
        "api_key",
    }
)


def sanitize_for_trace(value: Any) -> Any:
    """Recursively redact secrets/tokens and truncate oversized payloads for traces & SSE."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).lower() in _REDACT_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = sanitize_for_trace(v)
        return out
    if isinstance(value, list):
        if len(value) > 10:
            return [sanitize_for_trace(x) for x in value[:10]] + [
                f"...({len(value) - 10} more items)"
            ]
        return [sanitize_for_trace(x) for x in value]
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "..."
    return value


class RealMcpBridge:
    """Connects to the authenticated Streamable HTTP /mcp endpoint using the user's bearer JWT."""

    def __init__(self, *, mcp_url: str, bearer_token: str) -> None:
        self._mcp_url = mcp_url
        self._bearer_token = bearer_token

    async def discover_tools(self) -> list[ToolDefinition]:
        """Dynamically fetch tool schemas from /mcp via official MCP ClientSession."""
        async with (
            streamablehttp_client(
                self._mcp_url,
                headers={"Authorization": f"Bearer {self._bearer_token}"},
            ) as (read_stream, write_stream, _),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            listed = await session.list_tools()
            return [
                ToolDefinition(
                    name=t.name,
                    description=t.description or "",
                    parameters=dict(t.inputSchema or {"type": "object", "properties": {}}),
                )
                for t in listed.tools
            ]

    async def call_tool(
        self,
        *,
        name: str,
        arguments: dict[str, Any],
    ) -> tuple[dict[str, Any], bool, int]:
        """Execute one real MCP tool call; return (payload, is_error, duration_ms)."""
        t0 = time.perf_counter()
        async with (
            streamablehttp_client(
                self._mcp_url,
                headers={"Authorization": f"Bearer {self._bearer_token}"},
            ) as (read_stream, write_stream, _),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            result = await session.call_tool(name, arguments)
        duration_ms = int((time.perf_counter() - t0) * 1000)
        if result.structuredContent is not None:
            payload = dict(result.structuredContent)
        elif result.content:
            raw = result.content[0].text
            try:
                parsed = json.loads(raw)
                payload = parsed if isinstance(parsed, dict) else {"result": parsed}
            except (json.JSONDecodeError, TypeError, ValueError):
                payload = {"result": raw}
        else:
            payload = {}
        return payload, bool(result.isError), duration_ms
