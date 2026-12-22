"""Canonical structured domain/policy error codes (shared by REST and Phase 3 MCP)."""

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """Typed error codes returned cleanly across REST and MCP boundaries."""

    NOT_FOUND = "NOT_FOUND"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    DIET_VIOLATION = "DIET_VIOLATION"
    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    CART_EMPTY = "CART_EMPTY"
    CART_RESTAURANT_CONFLICT = "CART_RESTAURANT_CONFLICT"
    SUBSTITUTION_FAILED = "SUBSTITUTION_FAILED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    BUDGET_OVERRIDE_REQUIRED = "BUDGET_OVERRIDE_REQUIRED"
    BIG_ORDER_ACK_REQUIRED = "BIG_ORDER_ACK_REQUIRED"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_ALREADY_USED = "CONFIRMATION_ALREADY_USED"
    CONFIRMATION_SUPERSEDED = "CONFIRMATION_SUPERSEDED"
    PRICE_CHANGED = "PRICE_CHANGED"
    INVALID_ADDRESS = "INVALID_ADDRESS"
    INVALID_COORDINATES = "INVALID_COORDINATES"
    ORDER_NOT_CANCELLABLE = "ORDER_NOT_CANCELLABLE"
    ILLEGAL_STATE_TRANSITION = "ILLEGAL_STATE_TRANSITION"
    DUPLICATE_TRANSITION_EVENT = "DUPLICATE_TRANSITION_EVENT"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    FORBIDDEN = "FORBIDDEN"
    INVALID_STATE = "INVALID_STATE"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    OUT_OF_SERVICE_AREA = "OUT_OF_SERVICE_AREA"
    ETA_EXCEEDED = "ETA_EXCEEDED"


class CommerceError(Exception):
    """Pure domain exception with structured code, message, policy rule & HTTP status."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        http_status: int = 400,
        policy_rule: str | None = None,
        details: dict[str, Any] | None = None,
        retryable: bool = False,
        suggested_action: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.policy_rule = policy_rule
        self.details = details or {}
        self.retryable = retryable
        self.suggested_action = suggested_action

    def to_payload(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "policy_rule": self.policy_rule,
            "details": self.details,
            "retryable": self.retryable,
            "suggested_action": self.suggested_action,
        }
