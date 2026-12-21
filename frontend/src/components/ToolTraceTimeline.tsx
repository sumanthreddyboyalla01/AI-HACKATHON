"use client";

import React, { useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, ShieldAlert, Terminal } from "lucide-react";
import { formatDurationMs, humanizeToolAction } from "@/lib/format";
import type { ToolTraceView } from "@/lib/types";

interface Props {
  traces: ToolTraceView[];
  defaultOpen?: boolean;
}

function summarizeResult(trace: ToolTraceView): string {
  const s = trace.result_summary;
  if (!s) return trace.error_code ?? (trace.is_error ? "Failed" : "Completed");
  if (trace.is_error) {
    const err = s.error as Record<string, unknown> | undefined;
    if (err && typeof err.message === "string") return err.message;
    if (typeof s.blocked === "string") return s.blocked;
    return trace.error_code ?? "Blocked by policy";
  }
  if (trace.tool_name === "search_restaurants") {
    const total = s.total_matches;
    return typeof total === "number"
      ? `${total} eligible match${total === 1 ? "" : "es"}`
      : "Search completed";
  }
  if (trace.tool_name === "get_menu") {
    const rest = s.restaurant as Record<string, unknown> | undefined;
    const exc = s.excluded_unsafe_count;
    return `${typeof rest?.name === "string" ? rest.name : "Menu"}${
      typeof exc === "number" && exc > 0 ? ` · ${exc} unsafe hidden` : ""
    }`;
  }
  if (trace.tool_name === "preview_order") {
    return typeof s.total_inr === "number" ? `Preview ₹${s.total_inr}` : "Preview ready";
  }
  if (trace.tool_name === "place_order") {
    return typeof s.order_number === "string" ? `Order ${s.order_number}` : "Order placed";
  }
  if (typeof s.item_count === "number") {
    return `${s.item_count} item${s.item_count === 1 ? "" : "s"} in cart`;
  }
  return "Completed";
}

export function ToolTraceTimeline({ traces, defaultOpen = false }: Props) {
  const [open, setOpen] = useState(defaultOpen);
  if (!traces.length) return null;

  const hasError = traces.some((t) => t.is_error);

  return (
    <div className="mt-3 rounded-md border border-[var(--border)] bg-[var(--surface-muted)]/60">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs text-[var(--ink-secondary)] transition-colors hover:text-[var(--ink)]"
      >
        <span className="flex items-center gap-2 font-mono">
          <Terminal className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
          <span>
            {traces.length} MCP step{traces.length === 1 ? "" : "s"}
            {hasError ? " · policy/error noted" : ""}
          </span>
        </span>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        )}
      </button>

      {open && (
        <ol className="divide-y divide-[var(--border)] border-t border-[var(--border)] px-3 py-1">
          {traces.map((trace) => {
            const isPolicyDeny =
              trace.is_error &&
              (trace.policy_decision === "DENY" ||
                trace.policy_decision === "DENY_APPROVAL_GATE" ||
                trace.error_code === "APPROVAL_REQUIRED" ||
                trace.error_code === "DIET_VIOLATION" ||
                trace.error_code === "ALLERGEN_VIOLATION" ||
                trace.error_code === "BUDGET_EXCEEDED" ||
                trace.error_code === "RESTAURANT_CLOSED");
            return (
              <li
                key={trace.id}
                className="flex items-start justify-between gap-3 py-2 text-xs"
              >
                <div className="flex min-w-0 items-start gap-2">
                  {isPolicyDeny ? (
                    <ShieldAlert
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--warn)]"
                      aria-hidden="true"
                    />
                  ) : trace.is_error ? (
                    <AlertTriangle
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--danger)]"
                      aria-hidden="true"
                    />
                  ) : (
                    <CheckCircle2
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--safe)]"
                      aria-hidden="true"
                    />
                  )}
                  <div className="min-w-0">
                    <div className="font-medium text-[var(--ink)]">
                      {humanizeToolAction(trace.tool_name)}
                    </div>
                    <div className="font-mono text-[11px] text-[var(--ink-muted)]">
                      {trace.tool_name} ·{" "}
                      <span
                        className={
                          isPolicyDeny
                            ? "text-[var(--warn)]"
                            : trace.is_error
                              ? "text-[var(--danger)]"
                              : "text-[var(--safe)]"
                        }
                      >
                        {isPolicyDeny ? "blocked by policy" : trace.is_error ? "technical error" : "ok"}
                      </span>{" "}
                      · {summarizeResult(trace)}
                    </div>
                  </div>
                </div>
                <span className="shrink-0 font-mono text-[11px] text-[var(--ink-muted)]">
                  {formatDurationMs(trace.duration_ms)}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
