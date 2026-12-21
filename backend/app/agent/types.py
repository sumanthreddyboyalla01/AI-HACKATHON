"""Provider-agnostic types for the Genie hybrid agent."""

from dataclasses import dataclass, field
from typing import Any, Literal


class ProviderUnavailableError(RuntimeError):
    """Raised honestly when no real LLM provider key is set or all providers fail."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass(slots=True)
class ToolDefinition:
    """MCP tool schema normalized for LLM tool-calling adapters."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(slots=True)
class ToolCallProposal:
    """A tool call proposed by the untrusted LLM planner."""

    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class LLMMessage:
    """Structured message in provider-agnostic format."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCallProposal] = field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None


@dataclass(slots=True)
class LLMUsage:
    """Actual token usage & configured estimated USD cost."""

    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    latency_ms: int


@dataclass(slots=True)
class LLMResponse:
    """Result of one real LLM invocation."""

    text: str
    tool_calls: list[ToolCallProposal]
    usage: LLMUsage
    finish_reason: str = "stop"
