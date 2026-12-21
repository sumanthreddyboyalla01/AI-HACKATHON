"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  History,
  Plus,
  RotateCcw,
  Send,
  ShieldCheck,
  ShoppingBag,
  Square,
  X,
} from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { useCart } from "@/components/CartProvider";
import { CartPanel } from "@/components/CartPanel";
import { ContextCard } from "@/components/ContextCard";
import { SafeMessageText } from "@/components/SafeMessageText";
import { ToolTraceTimeline } from "@/components/ToolTraceTimeline";
import { SpeechOutputButton, VoiceRecordButton } from "@/components/VoiceControls";
import { ApiClientError, apiFetch, buildJsonHeaders, parseErrorResponse } from "@/lib/client-api";
import {
  formatAllergenLabel,
  formatDietLabel,
  formatInrFromPaise,
  humanizeToolAction,
} from "@/lib/format";
import { createSseParser } from "@/lib/sse";
import type {
  CartViewResponse,
  ChatMessageView,
  ConversationDetail,
  ConversationSummary,
  ToolTraceView,
} from "@/lib/types";

const SUGGESTIONS = [
  "Something spicy under ₹300 that arrives in 30 minutes",
  "Kuch light jain dinner dikhao",
  "What safe options match my profile right now?",
  "Preview my current cart",
];

function makeClientMsgId(): string {
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export default function ChatPage() {
  const { profile, markSessionExpired } = useAuth();
  const { cart, refreshCart, applyServerCart } = useCart();

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [convState, setConvState] = useState<string>("IDLE");
  const [messages, setMessages] = useState<ChatMessageView[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [liveStatus, setLiveStatus] = useState<string | null>(null);
  const [liveTraces, setLiveTraces] = useState<ToolTraceView[]>([]);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [lastFailedAttempt, setLastFailedAttempt] = useState<{
    message: string;
    clientMessageId: string;
  } | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [cartDrawerOpen, setCartDrawerOpen] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [autoSpeak, setAutoSpeak] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  const loadConversations = useCallback(async () => {
    try {
      const list = await apiFetch<ConversationSummary[]>("/api/bff/conversations");
      setConversations(list);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) markSessionExpired();
    }
  }, [markSessionExpired]);

  useEffect(() => {
    if (profile) {
      void loadConversations();
    }
  }, [profile, loadConversations]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming, liveStatus]);

  const openConversation = useCallback(
    async (convId: string) => {
      setStreamError(null);
      setLastFailedAttempt(null);
      try {
        const detail = await apiFetch<ConversationDetail>(
          `/api/bff/conversations/${encodeURIComponent(convId)}`,
        );
        setActiveConvId(detail.id);
        setConvState(detail.state);
        const mapped: ChatMessageView[] = detail.messages.map((m, idx) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          language_hint: m.language_hint,
          created_at: m.created_at,
          // Attach persisted traces cleanly on the final assistant message if present
          traces:
            m.role === "assistant" && idx === detail.messages.length - 1
              ? detail.tool_traces
              : undefined,
        }));
        setMessages(mapped);
        setHistoryOpen(false);
      } catch (err) {
        setStreamError(err instanceof Error ? err.message : "Could not load conversation.");
      }
    },
    [],
  );

  const startNewConversation = () => {
    abortRef.current?.abort();
    setStreaming(false);
    setActiveConvId(null);
    setConvState("IDLE");
    setMessages([]);
    setLiveTraces([]);
    setLiveStatus(null);
    setStreamError(null);
    setLastFailedAttempt(null);
    setHistoryOpen(false);
  };

  const sendMessage = async (textToSend: string, reuseClientMsgId?: string) => {
    const trimmed = textToSend.trim();
    if (!trimmed || streaming) return;

    const clientMessageId = reuseClientMsgId ?? makeClientMsgId();
    setStreamError(null);
    setLastFailedAttempt(null);
    setInput("");
    setStreaming(true);
    setLiveStatus("Connecting to Genie & MCP...");
    setLiveTraces([]);

    if (!reuseClientMsgId) {
      setMessages((prev) => [
        ...prev,
        {
          id: clientMessageId,
          role: "user",
          content: trimmed,
          created_at: new Date().toISOString(),
        },
      ]);
    }

    const controller = new AbortController();
    abortRef.current = controller;

    let assistantText = "";
    const collectedTraces: ToolTraceView[] = [];
    const safetyNotes: Array<{ tool: string; decision: string; reason: string }> = [];
    let resolvedConvId = activeConvId;
    let sawError = false;

    try {
      const res = await fetch("/api/bff/chat/stream", {
        method: "POST",
        headers: buildJsonHeaders(),
        credentials: "same-origin",
        signal: controller.signal,
        body: JSON.stringify({
          message: trimmed,
          conversation_id: activeConvId,
          client_message_id: clientMessageId,
        }),
      });

      if (!res.ok) {
        const apiErr = await parseErrorResponse(res);
        if (apiErr.status === 401) markSessionExpired();
        throw apiErr;
      }

      if (!res.body) throw new Error("Empty response stream.");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      const parser = createSseParser((ev) => {
        const d = ev.data;
        if (ev.event === "conversation_init" && typeof d.conversation_id === "string") {
          resolvedConvId = d.conversation_id;
          setActiveConvId(d.conversation_id);
          if (typeof d.state === "string") setConvState(d.state);
        } else if (ev.event === "tool_start" && typeof d.tool_name === "string") {
          setLiveStatus(`${humanizeToolAction(d.tool_name)}...`);
        } else if (ev.event === "tool_result" && typeof d.tool_name === "string") {
          const trace: ToolTraceView = {
            id: `${Date.now()}-${collectedTraces.length}`,
            tool_name: d.tool_name,
            is_error: Boolean(d.is_error),
            error_code: typeof d.error_code === "string" ? d.error_code : null,
            duration_ms: typeof d.duration_ms === "number" ? d.duration_ms : 0,
            policy_decision: Boolean(d.is_error) ? "DENY" : "ALLOW",
            result_summary:
              typeof d.summary === "object" && d.summary !== null
                ? (d.summary as Record<string, unknown>)
                : undefined,
          };
          collectedTraces.push(trace);
          setLiveTraces([...collectedTraces]);
          setLiveStatus("Synthesizing response...");
        } else if (ev.event === "policy_decision") {
          safetyNotes.push({
            tool: String(d.tool ?? "policy"),
            decision: String(d.decision ?? "DENY"),
            reason: String(d.reason ?? "Policy check applied"),
          });
        } else if (ev.event === "cart_update") {
          const maybeCart = d as unknown as CartViewResponse;
          if (Array.isArray(maybeCart.items) && typeof maybeCart.total_paise === "number") {
            applyServerCart(maybeCart);
          } else {
            void refreshCart();
          }
        } else if (ev.event === "order_update" || ev.event === "confirmation_required") {
          void refreshCart();
        } else if (ev.event === "text_delta" && typeof d.text === "string") {
          assistantText = assistantText ? `${assistantText}${d.text}` : d.text;
        } else if (ev.event === "error") {
          sawError = true;
          const msg =
            typeof d.message === "string" ? d.message : "Genie encountered a temporary error.";
          setStreamError(msg);
          setLastFailedAttempt({ message: trimmed, clientMessageId });
        } else if (ev.event === "done") {
          if (typeof d.state === "string") setConvState(d.state);
        }
      });

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        parser.push(decoder.decode(value, { stream: true }));
      }
      parser.finish();

      if (assistantText || collectedTraces.length > 0 || safetyNotes.length > 0) {
        setMessages((prev) => [
          ...prev,
          {
            id: `asst-${Date.now()}`,
            role: "assistant",
            content:
              assistantText ||
              (sawError
                ? "I could not finish this request. No unauthorized order was placed."
                : "Done."),
            created_at: new Date().toISOString(),
            traces: collectedTraces,
            safetyNotes,
          },
        ]);
      }

      if (resolvedConvId) {
        void loadConversations();
      }
      void refreshCart();
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        setStreamError("Response stream cancelled. Your cart and orders remain consistent.");
        void refreshCart();
      } else {
        setStreamError(err instanceof Error ? err.message : "Network error while contacting Genie.");
        setLastFailedAttempt({ message: trimmed, clientMessageId });
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      setLiveStatus(null);
      setLiveTraces([]);
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  return (
    <div className="mx-auto flex h-[calc(100dvh-4rem)] max-w-[1440px] flex-col lg:flex-row">
      {/* Desktop Left History Rail */}
      <aside
        aria-label="Conversation history"
        className="hidden w-64 shrink-0 flex-col border-r border-[var(--border)] bg-[var(--surface-muted)]/40 lg:flex"
      >
        <div className="border-b border-[var(--border)] p-4">
          <button
            type="button"
            onClick={startNewConversation}
            className="flex w-full items-center justify-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-2 text-sm font-medium text-[var(--ink)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)]"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            New conversation
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          <p className="px-2 pb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-[var(--ink-muted)]">
            History
          </p>
          {conversations.length === 0 ? (
            <p className="px-2 text-xs text-[var(--ink-muted)]">
              No past conversations yet.
            </p>
          ) : (
            <ul className="space-y-1">
              {conversations.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    onClick={() => void openConversation(c.id)}
                    className={`w-full rounded-md px-2.5 py-2 text-left text-xs transition-colors ${
                      activeConvId === c.id
                        ? "bg-[var(--surface)] font-medium text-[var(--ink)] shadow-xs"
                        : "text-[var(--ink-secondary)] hover:bg-[var(--surface)]/70"
                    }`}
                  >
                    <span className="block truncate">{c.title}</span>
                    <span className="mt-0.5 block font-mono text-[10px] text-[var(--ink-muted)]">
                      {c.state.toLowerCase().replaceAll("_", " ")}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>

      {/* Center Conversation Workspace */}
      <section className="flex min-w-0 flex-1 flex-col bg-[var(--bg)]">
        {/* Saved Restrictions Safety Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-4 py-2.5 sm:px-6">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--ink-secondary)]">
            <span className="inline-flex items-center gap-1.5 font-medium text-[var(--safe)]">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              {profile ? formatDietLabel(profile.diet) : "Loading..."}
            </span>
            {profile?.allergens && profile.allergens.length > 0 && (
              <span>
                No{" "}
                <strong className="font-medium text-[var(--danger)]">
                  {profile.allergens.map(formatAllergenLabel).join(", ")}
                </strong>
              </span>
            )}
            {profile?.city && <span>{profile.city}</span>}
            {profile?.budget_paise != null && (
              <span>Budget {formatInrFromPaise(profile.budget_paise)}</span>
            )}
            <Link
              href="/profile"
              className="text-[var(--accent)] underline underline-offset-2"
            >
              Edit
            </Link>
            <button
              type="button"
              aria-pressed={autoSpeak}
              onClick={() => setAutoSpeak((v) => !v)}
              className={`rounded border px-2 py-0.5 text-[11px] transition-colors ${
                autoSpeak
                  ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "border-[var(--border)] text-[var(--ink-muted)] hover:text-[var(--ink)]"
              }`}
            >
              Auto-speak: {autoSpeak ? "On" : "Off"}
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setHistoryOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] lg:hidden"
            >
              <History className="h-3.5 w-3.5" aria-hidden="true" />
              History
            </button>
            <button
              type="button"
              onClick={() => setCartDrawerOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] lg:hidden"
            >
              <ShoppingBag className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
              Cart ({cart?.item_count ?? 0})
            </button>
          </div>
        </div>

        {/* Message Stream */}
        <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
          <div className="mx-auto max-w-2xl space-y-6">
            <ContextCard compact onQuickPrompt={(prompt) => setInput(prompt)} />
            {messages.length === 0 ? (
              <div className="animate-enter py-8 sm:py-14">
                <p className="font-mono text-xs uppercase tracking-[0.18em] text-[var(--accent)]">
                  Twiggy Genie
                </p>
                <h1 className="mt-2 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
                  What would you like to eat today?
                </h1>
                <p className="mt-3 max-w-lg text-sm leading-relaxed text-[var(--ink-secondary)]">
                  Ask in English or Hinglish. Every recommendation respects your saved profile, and
                  orders are never placed without a fresh preview and your explicit confirmation.
                </p>
                <div className="mt-6 grid gap-2 sm:grid-cols-2">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => void sendMessage(s)}
                      className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-left text-sm text-[var(--ink)] transition-colors hover:border-[var(--accent)] hover:bg-[var(--accent-soft)]/40"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg, idx) => (
                <div
                  key={msg.id}
                  className={
                    msg.role === "user" ? "flex justify-end" : "flex justify-start"
                  }
                >
                  {msg.role === "user" ? (
                    <div className="max-w-[85%] rounded-lg bg-[var(--ink)] px-4 py-2.5 text-sm leading-relaxed text-white">
                      {msg.content}
                    </div>
                  ) : (
                    <div className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-4">
                      <div className="mb-2 flex items-center justify-between">
                        <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--accent)]">
                          Genie
                        </span>
                      </div>
                      <SafeMessageText text={msg.content} />
                      <SpeechOutputButton
                        text={msg.content}
                        autoPlay={autoSpeak && idx === messages.length - 1 && !streaming}
                      />
                      {msg.safetyNotes && msg.safetyNotes.length > 0 && (
                        <div className="mt-3 space-y-1">
                          {msg.safetyNotes.map((n, idx) => (
                            <p
                              key={idx}
                              className="rounded bg-[var(--warn-soft)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--warn)]"
                            >
                              {n.decision}: {n.reason}
                            </p>
                          ))}
                        </div>
                      )}
                      {msg.traces && msg.traces.length > 0 && (
                        <ToolTraceTimeline traces={msg.traces} />
                      )}
                    </div>
                  )}
                </div>
              ))
            )}

            {streaming && (
              <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-4">
                <div className="flex items-center gap-2 text-xs text-[var(--ink-secondary)]">
                  <span className="animate-stream-dot inline-block h-2 w-2 rounded-full bg-[var(--accent)]" />
                  <span className="font-mono">{liveStatus ?? "Thinking..."}</span>
                </div>
                {liveTraces.length > 0 && (
                  <ToolTraceTimeline traces={liveTraces} defaultOpen />
                )}
              </div>
            )}

            {streamError && (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-3 text-sm text-[var(--danger)]"
              >
                <span>{streamError}</span>
                {lastFailedAttempt && (
                  <button
                    type="button"
                    onClick={() =>
                      void sendMessage(lastFailedAttempt.message, lastFailedAttempt.clientMessageId)
                    }
                    className="inline-flex items-center gap-1.5 rounded border border-[var(--danger)]/40 bg-white px-2.5 py-1 text-xs font-medium text-[var(--danger)]"
                  >
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    Retry safely
                  </button>
                )}
              </div>
            )}

            {(convState === "AWAITING_ORDER_CONFIRMATION" ||
              convState === "BUDGET_APPROVAL_REQUIRED" ||
              convState === "HIGH_VALUE_APPROVAL_REQUIRED") &&
              cart &&
              cart.items.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--accent)]/40 bg-[var(--accent-soft)]/60 px-4 py-3">
                  <div>
                    <p className="text-sm font-semibold text-[var(--ink)]">
                      Preview ready for explicit approval
                    </p>
                    <p className="text-xs text-[var(--ink-secondary)]">
                      Reply clearly here or complete the separate approval step on checkout.
                    </p>
                  </div>
                  <Link
                    href="/checkout"
                    className="rounded-md bg-[var(--accent)] px-3.5 py-2 text-xs font-medium text-white hover:bg-[var(--accent-hover)]"
                  >
                    Open checkout
                  </Link>
                </div>
              )}

            <div ref={scrollEndRef} />
          </div>
        </div>

        {/* Composer */}
        <div className="border-t border-[var(--border)] bg-[var(--surface)] px-4 py-3 sm:px-6">
          {voiceNotice && (
            <div
              role="status"
              className="mx-auto mb-2 flex max-w-2xl items-center justify-between gap-2 rounded-md border border-[var(--accent)]/30 bg-[var(--accent-soft)] px-3 py-1.5 text-xs text-[var(--ink)]"
            >
              <span>{voiceNotice}</span>
              <button
                type="button"
                aria-label="Dismiss voice notice"
                onClick={() => setVoiceNotice(null)}
                className="text-[var(--ink-muted)] hover:text-[var(--ink)]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setVoiceNotice(null);
              void sendMessage(input);
            }}
            className="mx-auto flex max-w-2xl items-end gap-2"
          >
            <VoiceRecordButton
              disabled={streaming}
              onTranscript={(transcript, notice) => {
                setInput((prev) => (prev.trim() ? `${prev.trim()} ${transcript}` : transcript));
                setStreamError(null);
                setVoiceNotice(
                  notice ||
                    "Transcript inserted below — review and edit before sending. Voice never auto-places orders.",
                );
              }}
              onError={(msg) => setStreamError(msg)}
            />
            <label htmlFor="chat-composer" className="sr-only">
              Ask Genie what to order
            </label>
            <textarea
              id="chat-composer"
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendMessage(input);
                }
              }}
              placeholder="Ask Genie in English or Hinglish..."
              className="max-h-32 min-h-[44px] flex-1 resize-none rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)] focus:border-[var(--accent)]"
            />
            {streaming ? (
              <button
                type="button"
                onClick={handleStop}
                aria-label="Stop generating"
                className="inline-flex h-[44px] items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--surface-muted)] px-4 text-sm font-medium text-[var(--ink)] hover:bg-[var(--danger-soft)] hover:text-[var(--danger)]"
              >
                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                aria-label="Send message"
                className="inline-flex h-[44px] items-center gap-1.5 rounded-md bg-[var(--ink)] px-4 text-sm font-medium text-white transition-colors hover:bg-[var(--accent)] disabled:opacity-40"
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span className="hidden sm:inline">Send</span>
              </button>
            )}
          </form>
          <p className="mx-auto mt-1.5 max-w-2xl text-[11px] text-[var(--ink-muted)]">
            Dataset allergen checks cannot guarantee against cross-contamination.
          </p>
        </div>
      </section>

      {/* Desktop Right Live Cart Rail */}
      <div className="hidden w-80 shrink-0 lg:block">
        <CartPanel />
      </div>

      {/* Mobile History Drawer */}
      {historyOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Conversation history">
          <button
            type="button"
            aria-label="Close history"
            className="flex-1 bg-black/30"
            onClick={() => setHistoryOpen(false)}
          />
          <div className="flex w-72 flex-col bg-[var(--surface)] shadow-xl">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
              <span className="font-display text-lg">History</span>
              <button type="button" onClick={() => setHistoryOpen(false)} aria-label="Close">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-3">
              <button
                type="button"
                onClick={startNewConversation}
                className="flex w-full items-center justify-center gap-2 rounded-md border border-[var(--border-strong)] px-3 py-2 text-sm font-medium"
              >
                <Plus className="h-4 w-4" /> New conversation
              </button>
            </div>
            <ul className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
              {conversations.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    onClick={() => void openConversation(c.id)}
                    className="w-full rounded-md px-3 py-2 text-left text-xs hover:bg-[var(--surface-muted)]"
                  >
                    <span className="block truncate font-medium">{c.title}</span>
                    <span className="font-mono text-[10px] text-[var(--ink-muted)]">{c.state}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Mobile Cart Drawer */}
      {cartDrawerOpen && (
        <div className="fixed inset-0 z-50 flex justify-end lg:hidden" role="dialog" aria-modal="true" aria-label="Your cart">
          <button
            type="button"
            aria-label="Close cart"
            className="flex-1 bg-black/30"
            onClick={() => setCartDrawerOpen(false)}
          />
          <div className="relative flex w-80 max-w-[90vw] flex-col bg-[var(--surface)] shadow-xl">
            <button
              type="button"
              onClick={() => setCartDrawerOpen(false)}
              aria-label="Close cart drawer"
              className="absolute right-3 top-3.5 z-10 rounded p-1 text-[var(--ink-muted)] hover:text-[var(--ink)]"
            >
              <X className="h-5 w-5" />
            </button>
            <CartPanel compact onNavigateCheckout={() => setCartDrawerOpen(false)} />
          </div>
        </div>
      )}
    </div>
  );
}
