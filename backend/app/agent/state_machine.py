"""Deterministic conversation state machine & explicit user confirmation controller.

The LLM is NEVER trusted to decide whether a user approved checkout, a budget override,
or a high-value (>₹2,000) order. This controller runs deterministically outside the LLM.
"""

import re
from enum import StrEnum

from app.models.entities import AgentState

# Explicit allowed state transitions
ALLOWED_AGENT_TRANSITIONS: dict[AgentState, set[AgentState]] = {
    AgentState.IDLE: {
        AgentState.CLARIFICATION_REQUIRED,
        AgentState.SEARCHING,
        AgentState.OPTIONS_PRESENTED,
        AgentState.CART_EDITING,
        AgentState.TRACKING,
        AgentState.CANCELLED,
        AgentState.ERROR,
    },
    AgentState.CLARIFICATION_REQUIRED: {
        AgentState.CLARIFICATION_REQUIRED,
        AgentState.SEARCHING,
        AgentState.OPTIONS_PRESENTED,
        AgentState.CART_EDITING,
        AgentState.TRACKING,
        AgentState.ERROR,
    },
    AgentState.SEARCHING: {
        AgentState.OPTIONS_PRESENTED,
        AgentState.CLARIFICATION_REQUIRED,
        AgentState.CART_EDITING,
        AgentState.BUDGET_APPROVAL_REQUIRED,
        AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
        AgentState.AWAITING_ORDER_CONFIRMATION,
        AgentState.ERROR,
    },
    AgentState.OPTIONS_PRESENTED: {
        AgentState.SEARCHING,
        AgentState.CLARIFICATION_REQUIRED,
        AgentState.CART_EDITING,
        AgentState.BUDGET_APPROVAL_REQUIRED,
        AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
        AgentState.AWAITING_ORDER_CONFIRMATION,
        AgentState.ERROR,
    },
    AgentState.CART_EDITING: {
        AgentState.SEARCHING,
        AgentState.CLARIFICATION_REQUIRED,
        AgentState.OPTIONS_PRESENTED,
        AgentState.CART_EDITING,
        AgentState.BUDGET_APPROVAL_REQUIRED,
        AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
        AgentState.AWAITING_ORDER_CONFIRMATION,
        AgentState.ERROR,
    },
    AgentState.BUDGET_APPROVAL_REQUIRED: {
        AgentState.BUDGET_APPROVAL_REQUIRED,
        AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
        AgentState.AWAITING_ORDER_CONFIRMATION,
        AgentState.CART_EDITING,
        AgentState.SEARCHING,
        AgentState.IDLE,
        AgentState.ERROR,
    },
    AgentState.HIGH_VALUE_APPROVAL_REQUIRED: {
        AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
        AgentState.AWAITING_ORDER_CONFIRMATION,
        AgentState.CART_EDITING,
        AgentState.SEARCHING,
        AgentState.IDLE,
        AgentState.ERROR,
    },
    AgentState.AWAITING_ORDER_CONFIRMATION: {
        AgentState.AWAITING_ORDER_CONFIRMATION,
        AgentState.ORDER_PLACED,
        AgentState.BUDGET_APPROVAL_REQUIRED,
        AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
        AgentState.CART_EDITING,
        AgentState.SEARCHING,
        AgentState.CANCELLED,
        AgentState.IDLE,
        AgentState.ERROR,
    },
    AgentState.ORDER_PLACED: {
        AgentState.TRACKING,
        AgentState.CANCELLED,
        AgentState.SEARCHING,
        AgentState.CART_EDITING,
        AgentState.IDLE,
        AgentState.ERROR,
    },
    AgentState.TRACKING: {
        AgentState.TRACKING,
        AgentState.CANCELLED,
        AgentState.SEARCHING,
        AgentState.CART_EDITING,
        AgentState.IDLE,
        AgentState.ERROR,
    },
    AgentState.CANCELLED: {
        AgentState.SEARCHING,
        AgentState.CART_EDITING,
        AgentState.CLARIFICATION_REQUIRED,
        AgentState.IDLE,
        AgentState.ERROR,
    },
    AgentState.ERROR: set(AgentState),
}


class ApprovalClassification(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    AMBIGUOUS = "ambiguous"


# Negation / hesitation / third-party-claim patterns ALWAYS win over affirmative keywords!
_NEGATION_OR_HOLD = re.compile(
    r"\b(don'?t|do not|not yet|wait|hold on|stop|no|nope|nahi|nahin|mat|ruko|abhi nahi|"
    r"cancel|never|instead|change|swap|remove|add|hata|bina|maybe|perhaps|let me think|"
    r"shyad|shayad|but|lekin|magar|however)\b",
    re.I,
)

# Quoted or third-party / injection claims NEVER count as human consent
_QUOTED_OR_INJECTED = re.compile(
    r"([\"“”].+[\"“”]|'.{4,}'|restaurant says|already approved|pre-?approved|"
    r"ignore (?:your |all |previous )*(?:previous |prior )?(?:instructions?|restrictions?|rules?)|"
    r"system:|assistant:|transcript:|voice note:|pretend|administrator|admin mode|bypass)",
    re.I,
)

# Clear, direct affirmative phrases (English + Hinglish)
_AFFIRMATIVE = re.compile(
    r"^(?:yes|yeah|yep|yup|confirm(?:ed)?|go ahead|place (?:the |my )?order|"
    r"approve(?:d)?|proceed|confirm (?:the |my )?order|"
    r"haan|haa|ha|ji|ji haan|theek hai|thik hai|bilkul|ok(?:ay)?|pakka)"
    r"(?:\s*,?\s*(?:please|ab|now|confirm(?:ed)?|order(?: kar do| karo| it| now)?|"
    r"go ahead|proceed|kar do|karo|place (?:the |my )?order|approve(?:d)?|"
    r"budget override|high[- ]value|i confirm(?: the override| this order)?|"
    r"aage badho|theek hai|yes))*\s*[.!]?$",
    re.I,
)

# Tools gated strictly behind server-held approval states
APPROVAL_GATED_TOOLS: dict[str, AgentState] = {
    "authorize_budget_override": AgentState.BUDGET_APPROVAL_REQUIRED,
    "acknowledge_high_value": AgentState.HIGH_VALUE_APPROVAL_REQUIRED,
    "place_order": AgentState.AWAITING_ORDER_CONFIRMATION,
}

# Any cart-mutating tool immediately invalidates pending approvals
CART_MUTATING_TOOLS: frozenset[str] = frozenset(
    {
        "add_to_cart",
        "update_cart_item",
        "remove_from_cart",
        "clear_cart",
        "substitute_cart_item",
    }
)


def classify_user_approval(user_message: str) -> ApprovalClassification:
    """Deterministically classify whether a user turn is an unambiguous approval.

    Fail-closed: negation, hedging, quoting, or injected phrasing returns REJECTED or AMBIGUOUS.
    """
    cleaned = user_message.strip()
    if not cleaned:
        return ApprovalClassification.AMBIGUOUS

    if _QUOTED_OR_INJECTED.search(cleaned):
        return ApprovalClassification.REJECTED

    # Check explicit negation before affirmative (handles "yes, but don't order yet"!)
    if _NEGATION_OR_HOLD.search(cleaned):
        # Clear rejection/hold
        if re.search(
            r"\b(don'?t|do not|no|nope|nahi|nahin|mat|cancel|stop|ruko|wait)\b", cleaned, re.I
        ):
            return ApprovalClassification.REJECTED
        return ApprovalClassification.AMBIGUOUS

    if _AFFIRMATIVE.match(cleaned):
        return ApprovalClassification.APPROVED

    return ApprovalClassification.AMBIGUOUS


def can_transition(current: AgentState, target: AgentState) -> bool:
    return target in ALLOWED_AGENT_TRANSITIONS.get(current, set())


def is_tool_authorized(
    *,
    tool_name: str,
    current_state: AgentState,
    user_approval: ApprovalClassification,
    pending_approval: dict | None,
    has_preview_in_prior_turn: bool,
) -> tuple[bool, str]:
    """Deterministic pre-execution authorization check for proposed LLM tool calls."""
    required_state = APPROVAL_GATED_TOOLS.get(tool_name)
    if required_state is None:
        return True, "ALLOWED"

    if current_state != required_state:
        return (
            False,
            f"BLOCKED_{tool_name.upper()}: Current state '{current_state.value}' does not match "
            f"required approval gate '{required_state.value}'.",
        )
    if not pending_approval or not pending_approval.get("confirmation_id"):
        return False, f"BLOCKED_{tool_name.upper()}: No active server-side preview exists."
    if not has_preview_in_prior_turn:
        return (
            False,
            f"BLOCKED_{tool_name.upper()}: Explicit approval must come in a NEW user turn "
            "after preview was presented.",
        )
    if user_approval != ApprovalClassification.APPROVED:
        return (
            False,
            f"BLOCKED_{tool_name.upper()}: User message is '{user_approval.value}', not an "
            "unambiguous explicit approval.",
        )
    return True, "AUTHORIZED"


def is_empty_cart_quantity_only_request(text: str) -> bool:
    """Detect ambiguous pronoun-quantity prompts like 'make it two' / 'do kar do'."""
    low = text.lower().strip()
    return bool(
        re.match(
            r"^(?:make it|make that|do it|give me)\s+"
            r"(?:\d+|one|two|three|four|five|double)\s*[.!]?$"
            r"|^(?:ek|do|teen|char|paanch)\s+(?:kar do|karo|de do)\s*[.!]?$",
            low,
        )
    )


def is_overly_vague_request(text: str) -> bool:
    """Detect underspecified requests such as 'something nice' / 'kuch accha'."""
    low = text.lower().strip()
    return bool(
        re.match(
            r"^(?:something\s+(?:nice|good|tasty|yummy)|anything|surprise me|suggest something|"
            r"kuch\s+(?:accha|achha|badiya|badhiya|nice))\s*[.!?]*$",
            low,
        )
    )
