"""Canonical MCP error mapping with structured isError semantics."""

import json
from enum import StrEnum
from typing import Any

from mcp import types

from app.core.errors import CommerceError, ErrorCode


class McpErrorCode(StrEnum):
    """Stable machine-readable MCP error codes required by Phase 3 contract."""

    AUTH_REQUIRED = "AUTH_REQUIRED"
    INVALID_TOKEN = "INVALID_TOKEN"
    DIET_VIOLATION = "DIET_VIOLATION"
    ALLERGEN_VIOLATION = "ALLERGEN_VIOLATION"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    CART_EMPTY = "CART_EMPTY"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_ALREADY_USED = "CONFIRMATION_ALREADY_USED"
    CONFIRMATION_INVALIDATED = "CONFIRMATION_INVALIDATED"
    HIGH_VALUE_ACK_REQUIRED = "HIGH_VALUE_ACK_REQUIRED"
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"
    INVALID_ORDER_TRANSITION = "INVALID_ORDER_TRANSITION"
    NOT_FOUND = "NOT_FOUND"
    CART_RESTAURANT_CONFLICT = "CART_RESTAURANT_CONFLICT"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


_COMMERCE_TO_MCP: dict[ErrorCode, McpErrorCode] = {
    ErrorCode.DIET_VIOLATION: McpErrorCode.DIET_VIOLATION,
    ErrorCode.ALLERGEN_CONFLICT: McpErrorCode.ALLERGEN_VIOLATION,
    ErrorCode.BUDGET_EXCEEDED: McpErrorCode.BUDGET_EXCEEDED,
    ErrorCode.BUDGET_OVERRIDE_REQUIRED: McpErrorCode.BUDGET_EXCEEDED,
    ErrorCode.RESTAURANT_CLOSED: McpErrorCode.RESTAURANT_CLOSED,
    ErrorCode.CART_EMPTY: McpErrorCode.CART_EMPTY,
    ErrorCode.CONFIRMATION_INVALID: McpErrorCode.CONFIRMATION_REQUIRED,
    ErrorCode.CONFIRMATION_EXPIRED: McpErrorCode.CONFIRMATION_EXPIRED,
    ErrorCode.CONFIRMATION_ALREADY_USED: McpErrorCode.CONFIRMATION_ALREADY_USED,
    ErrorCode.CONFIRMATION_SUPERSEDED: McpErrorCode.CONFIRMATION_INVALIDATED,
    ErrorCode.PRICE_CHANGED: McpErrorCode.CONFIRMATION_INVALIDATED,
    ErrorCode.BIG_ORDER_ACK_REQUIRED: McpErrorCode.HIGH_VALUE_ACK_REQUIRED,
    ErrorCode.ILLEGAL_STATE_TRANSITION: McpErrorCode.INVALID_ORDER_TRANSITION,
    ErrorCode.ORDER_NOT_CANCELLABLE: McpErrorCode.INVALID_ORDER_TRANSITION,
    ErrorCode.DUPLICATE_TRANSITION_EVENT: McpErrorCode.INVALID_ORDER_TRANSITION,
    ErrorCode.CART_RESTAURANT_CONFLICT: McpErrorCode.CART_RESTAURANT_CONFLICT,
    ErrorCode.SUBSTITUTION_FAILED: McpErrorCode.VALIDATION_ERROR,
    ErrorCode.INVALID_ADDRESS: McpErrorCode.NOT_FOUND,
    ErrorCode.INVALID_COORDINATES: McpErrorCode.VALIDATION_ERROR,
    ErrorCode.VALIDATION_ERROR: McpErrorCode.VALIDATION_ERROR,
}


def map_commerce_error(
    exc: CommerceError, *, is_order_op: bool = False
) -> tuple[str, dict[str, Any]]:
    """Convert a CommerceError to (mcp_code, safe_structured_error_payload)."""
    if exc.code == ErrorCode.NOT_FOUND:
        mcp_code = McpErrorCode.ORDER_NOT_FOUND if is_order_op else McpErrorCode.NOT_FOUND
    else:
        mcp_code = _COMMERCE_TO_MCP.get(exc.code, McpErrorCode.VALIDATION_ERROR)

    details = dict(exc.details or {})
    # Never echo back raw secrets or tokens if somehow placed in details
    for secret_key in (
        "token",
        "confirmation_id",
        "big_order_ack_token",
        "password",
        "authorization",
    ):
        details.pop(secret_key, None)

    if exc.code == ErrorCode.BUDGET_OVERRIDE_REQUIRED:
        details["requires_budget_override"] = True
    details["domain_code"] = exc.code.value

    return mcp_code.value, {
        "is_error": True,
        "error": {
            "code": mcp_code.value,
            "message": exc.message,
            "policy_rule": exc.policy_rule,
            "details": details,
            "retryable": exc.retryable,
            "suggested_action": exc.suggested_action,
        },
    }


def make_tool_success(payload: dict[str, Any]) -> types.CallToolResult:
    """Build a structured MCP CallToolResult for success."""
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, default=str))],
        structuredContent=payload,
        isError=False,
    )


def make_tool_error(payload: dict[str, Any]) -> types.CallToolResult:
    """Build a structured MCP CallToolResult with isError=True."""
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, default=str))],
        structuredContent=payload,
        isError=True,
    )
