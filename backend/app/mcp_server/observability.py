"""Sanitized MCP observability metrics & structured logging (zero secrets/PII logged)."""

import logging
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("twiggy.mcp")


@dataclass
class _ToolStats:
    calls: int = 0
    successes: int = 0
    errors: int = 0
    error_codes: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    durations_ms: list[float] = field(default_factory=list)


class McpMetricsCollector:
    """In-process metrics collector tracking MCP tool counts, error codes, and latencies."""

    def __init__(self, max_samples_per_tool: int = 500) -> None:
        self._lock = threading.Lock()
        self._max_samples = max_samples_per_tool
        self._stats: dict[str, _ToolStats] = defaultdict(_ToolStats)

    def record(
        self,
        *,
        request_id: str,
        tool_name: str,
        duration_ms: float,
        success: bool,
        policy_decision: str,
        error_code: str | None = None,
    ) -> None:
        with self._lock:
            st = self._stats[tool_name]
            st.calls += 1
            if success:
                st.successes += 1
            else:
                st.errors += 1
                if error_code:
                    st.error_codes[error_code] += 1
            if len(st.durations_ms) >= self._max_samples:
                st.durations_ms.pop(0)
            st.durations_ms.append(round(duration_ms, 2))

        logger.info(
            "mcp_tool_call request_id=%s tool=%s duration_ms=%.2f outcome=%s "
            "policy=%s error_code=%s",
            request_id,
            tool_name,
            duration_ms,
            "ok" if success else "error",
            policy_decision,
            error_code or "-",
        )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            out: dict[str, Any] = {}
            for name, st in sorted(self._stats.items()):
                sorted_d = sorted(st.durations_ms)
                n = len(sorted_d)
                p50 = sorted_d[n // 2] if n else 0.0
                p95 = sorted_d[min(n - 1, int(n * 0.95))] if n else 0.0
                avg = round(sum(sorted_d) / n, 2) if n else 0.0
                out[name] = {
                    "calls": st.calls,
                    "successes": st.successes,
                    "errors": st.errors,
                    "error_codes": dict(st.error_codes),
                    "latency_ms": {"avg": avg, "p50": p50, "p95": p95, "samples": n},
                }
            return out

    def reset(self) -> None:
        with self._lock:
            self._stats.clear()


mcp_metrics = McpMetricsCollector()


def monotonic_ms() -> float:
    return time.perf_counter() * 1000.0
