"use client";

import React from "react";
import { splitSafeMarkdownLines } from "@/lib/format";

/** Renders bold **spans** and inline `code` safely as React nodes (ZERO dangerouslySetInnerHTML). */
function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-[var(--ink)]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-[var(--surface-muted)] px-1 py-0.5 font-mono text-[0.85em] text-[var(--ink)]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export function SafeMessageText({ text }: { text: string }) {
  const lines = splitSafeMarkdownLines(text);
  return (
    <div className="space-y-1.5 text-[15px] leading-relaxed text-[var(--ink)]">
      {lines.map((line, i) => {
        if (line.kind === "spacer") {
          return <div key={i} className="h-1" aria-hidden="true" />;
        }
        if (line.kind === "heading") {
          return (
            <p key={i} className="pt-1 font-display text-base font-medium text-[var(--ink)]">
              {renderInline(line.text)}
            </p>
          );
        }
        if (line.kind === "bullet") {
          return (
            <div key={i} className="flex gap-2 pl-1">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent)]" aria-hidden="true" />
              <span>{renderInline(line.text)}</span>
            </div>
          );
        }
        return (
          <p key={i} className="break-words">
            {renderInline(line.text)}
          </p>
        );
      })}
    </div>
  );
}
