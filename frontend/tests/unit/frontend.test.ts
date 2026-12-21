import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatDurationMs,
  formatInrFromPaise,
  humanizeToolAction,
  redactUiSecrets,
  splitSafeMarkdownLines,
} from "../../src/lib/format.ts";
import { createSseParser } from "../../src/lib/sse.ts";

describe("format helpers", () => {
  it("formats authoritative integer paise accurately", () => {
    assert.equal(formatInrFromPaise(0), "₹0");
    assert.equal(formatInrFromPaise(34300), "₹343");
    assert.equal(formatInrFromPaise(200050), "₹2,000.50");
  });

  it("formats durations and humanized MCP actions", () => {
    assert.equal(formatDurationMs(42), "42 ms");
    assert.equal(formatDurationMs(1850), "1.85 s");
    assert.match(humanizeToolAction("search_restaurants"), /Searching/);
  });

  it("redacts confirmation secrets and JWT-like strings from UI text", () => {
    const dirty =
      "Token cf_abc123def456ghi789 and eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig123456";
    const clean = redactUiSecrets(dirty);
    assert.ok(!clean.includes("cf_abc123def456ghi789"));
    assert.ok(!clean.includes("eyJhbGciOiJIUzI1NiJ9"));
    assert.ok(clean.includes("[redacted]"));
  });

  it("parses safe markdown lines without interpreting HTML tags", () => {
    const lines = splitSafeMarkdownLines("# Title\n- <script>alert(1)</script>\n\nHello");
    assert.deepEqual(
      lines.map((l) => l.kind),
      ["heading", "bullet", "spacer", "paragraph"],
    );
    assert.equal(lines[1].text, "<script>alert(1)</script>");
  });
});

describe("incremental SSE parser", () => {
  it("handles split TCP chunks, comments/heartbeats, and id replay fields", () => {
    const events: Array<{ id?: string; event: string; data: Record<string, unknown> }> = [];
    const parser = createSseParser((e) => events.push(e));

    parser.push(": heartbeat\n\nid: 7\nevent: order_status\n");
    parser.push('data: {"event_id":7,"status":"accepted"}\n\n');
    parser.push('event: text_delta\ndata: {"text":"Hello"}\n\n');
    parser.finish();

    assert.equal(events.length, 2);
    assert.deepEqual(events[0], {
      id: "7",
      event: "order_status",
      data: { event_id: 7, status: "accepted" },
    });
    assert.deepEqual(events[1], {
      id: undefined,
      event: "text_delta",
      data: { text: "Hello" },
    });
  });

  it("preserves malformed data safely without throwing", () => {
    const events: Array<{ event: string; data: Record<string, unknown> }> = [];
    const parser = createSseParser((e) => events.push(e));
    parser.push("event: custom\ndata: not-json\n\n");
    parser.finish();
    assert.deepEqual(events[0], {
      id: undefined,
      event: "custom",
      data: { raw: "not-json" },
    });
  });
});
