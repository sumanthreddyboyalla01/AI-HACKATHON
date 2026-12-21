"use client";

import React, { use, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, CheckCircle2, Clock, MapPin, Radio, XCircle } from "lucide-react";
import { apiFetch } from "@/lib/client-api";
import { formatInrFromPaise, formatOrderStatus } from "@/lib/format";
import { createSseParser } from "@/lib/sse";
import type { OrderEventView, OrderResponse, OrderStatus } from "@/lib/types";

const LIFECYCLE: OrderStatus[] = [
  "placed",
  "accepted",
  "preparing",
  "out_for_delivery",
  "delivered",
];

export default function OrderDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [events, setEvents] = useState<OrderEventView[]>([]);
  const [sseState, setSseState] = useState<"connecting" | "live" | "done" | "reconnecting">(
    "connecting",
  );
  const [loading, setLoading] = useState(true);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lastEventIdRef = useRef<number>(0);

  const loadOrder = useCallback(async () => {
    try {
      const o = await apiFetch<OrderResponse>(`/api/bff/orders/${encodeURIComponent(id)}`);
      setOrder(o);
      setEvents(o.events ?? []);
      const maxId = (o.events ?? []).reduce((m, e) => Math.max(m, e.id), 0);
      if (maxId > lastEventIdRef.current) lastEventIdRef.current = maxId;
      if (o.status === "delivered" || o.status === "cancelled") setSseState("done");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Order not found.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadOrder();
  }, [loadOrder]);

  const orderId = order?.order_id;
  const orderStatus = order?.status;

  // Real authenticated SSE stream with Last-Event-ID replay & reconnect
  useEffect(() => {
    if (!orderId || orderStatus === "delivered" || orderStatus === "cancelled") return;

    let cancelled = false;
    let hasConnected = false;
    let controller: AbortController | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = async () => {
      if (cancelled) return;
      controller = new AbortController();
      setSseState((prev) => (prev === "done" ? "done" : hasConnected ? "reconnecting" : "connecting"));

      try {
        const headers: Record<string, string> = {};
        if (lastEventIdRef.current > 0) {
          headers["Last-Event-ID"] = String(lastEventIdRef.current);
        }
        const res = await fetch(`/api/bff/orders/${encodeURIComponent(id)}/events`, {
          method: "GET",
          headers,
          credentials: "same-origin",
          signal: controller.signal,
        });
        if (!res.ok || !res.body) throw new Error("SSE stream unavailable");
        hasConnected = true;
        setSseState("live");

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        const parser = createSseParser((ev) => {
          if (ev.event !== "order_status") return;
          const d = ev.data;
          const evId = typeof d.event_id === "number" ? d.event_id : Number(ev.id ?? 0);
          const status = String(d.status) as OrderStatus;
          if (evId > lastEventIdRef.current) lastEventIdRef.current = evId;
          setEvents((prev) => {
            if (prev.some((x) => x.id === evId)) return prev;
            return [
              ...prev,
              {
                id: evId,
                status,
                message: String(d.message ?? ""),
                actor: String(d.actor ?? "simulator"),
                created_at: String(d.created_at ?? new Date().toISOString()),
              },
            ];
          });
          setOrder((prev) =>
            prev
              ? {
                  ...prev,
                  status,
                  cancellable: status === "placed" || status === "accepted" || status === "preparing",
                }
              : prev,
          );
          if (status === "delivered" || status === "cancelled") {
            setSseState("done");
            cancelled = true;
          }
        });

        while (!cancelled) {
          const { value, done } = await reader.read();
          if (done) break;
          parser.push(decoder.decode(value, { stream: true }));
        }
        parser.finish();
        if (!cancelled) {
          retryTimer = setTimeout(() => void connect(), 2500);
        }
      } catch {
        if (!cancelled) {
          setSseState("reconnecting");
          retryTimer = setTimeout(() => void connect(), 3000);
        }
      }
    };

    void connect();
    return () => {
      cancelled = true;
      controller?.abort();
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [id, orderId, orderStatus]);

  const handleCancel = async () => {
    setCancelling(true);
    setError(null);
    try {
      const updated = await apiFetch<OrderResponse>(
        `/api/bff/orders/${encodeURIComponent(id)}/cancel`,
        {
          method: "POST",
          body: JSON.stringify({ reason: "Cancelled by customer" }),
        },
      );
      setOrder(updated);
      setEvents(updated.events ?? []);
      setSseState("done");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel order.");
    } finally {
      setCancelling(false);
    }
  };

  if (loading) {
    return <div className="mx-auto max-w-3xl p-8 text-sm text-[var(--ink-muted)]">Loading order...</div>;
  }

  if (!order) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-16 text-center">
        <h1 className="font-display text-2xl">Order not found</h1>
        <p className="mt-2 text-sm text-[var(--danger)]">{error}</p>
        <Link href="/orders" className="mt-6 inline-block text-sm text-[var(--accent)] underline">
          Back to orders
        </Link>
      </div>
    );
  }

  const activeIdx = LIFECYCLE.indexOf(order.status);

  return (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
      <Link
        href="/orders"
        className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        Back to orders
      </Link>

      <div className="mt-4 flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border)] pb-6">
        <div>
          <p className="font-mono text-xs text-[var(--ink-muted)]">{order.order_number}</p>
          <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)]">
            {order.restaurant_name}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-[var(--ink-secondary)]">
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              Est. {order.eta_minutes} min
            </span>
            <span className="inline-flex items-center gap-1 font-mono text-[11px]">
              <Radio
                className={`h-3.5 w-3.5 ${
                  sseState === "live" ? "text-[var(--safe)]" : "text-[var(--ink-muted)]"
                }`}
                aria-hidden="true"
              />
              {sseState === "live"
                ? "Live SSE connected"
                : sseState === "done"
                  ? "Stream complete"
                  : sseState === "reconnecting"
                    ? "Reconnecting..."
                    : "Connecting..."}
            </span>
          </div>
        </div>

        <span className="rounded bg-[var(--accent-soft)] px-3 py-1 text-xs font-semibold text-[var(--accent)]">
          Simulated lifecycle
        </span>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-5 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-2.5 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      {/* Server-Driven Lifecycle Stepper */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        {order.status === "cancelled" ? (
          <div className="flex items-center gap-3 text-[var(--danger)]">
            <XCircle className="h-6 w-6 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-display text-xl">Order cancelled</p>
              <p className="text-xs text-[var(--ink-secondary)]">
                {order.cancel_reason ?? "Cancelled before delivery."}
              </p>
            </div>
          </div>
        ) : (
          <ol className="grid gap-3 sm:grid-cols-5">
            {LIFECYCLE.map((step, idx) => {
              const done = idx <= activeIdx;
              return (
                <li
                  key={step}
                  className={`rounded-md border p-3 text-center text-xs ${
                    done
                      ? "border-[var(--safe)] bg-[var(--safe-soft)] font-semibold text-[var(--safe)]"
                      : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink-muted)]"
                  }`}
                >
                  <CheckCircle2
                    className={`mx-auto mb-1 h-4 w-4 ${done ? "opacity-100" : "opacity-30"}`}
                    aria-hidden="true"
                  />
                  {formatOrderStatus(step)}
                </li>
              );
            })}
          </ol>
        )}

        <p className="mt-3 text-[11px] text-[var(--ink-muted)]">
          Delivery tracking is simulated on the server (persisted in PostgreSQL). No client timer
          advances order status.
        </p>

        {order.cancellable && (
          <div className="mt-4 border-t border-[var(--border)] pt-4">
            <button
              type="button"
              disabled={cancelling}
              onClick={() => void handleCancel()}
              className="rounded-md border border-[var(--danger)]/40 bg-[var(--danger-soft)] px-4 py-2 text-xs font-medium text-[var(--danger)] hover:bg-[var(--danger)] hover:text-white disabled:opacity-50"
            >
              {cancelling ? "Cancelling..." : "Cancel order"}
            </button>
          </div>
        )}
      </section>

      {/* Persisted Event Replay Log */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <h2 className="font-display text-lg font-medium text-[var(--ink)]">Event timeline</h2>
        <ul className="mt-3 divide-y divide-[var(--border)] text-xs">
          {events.map((ev) => (
            <li key={ev.id} className="flex items-start justify-between gap-3 py-2.5">
              <div>
                <span className="font-semibold text-[var(--ink)]">
                  {formatOrderStatus(ev.status)}
                </span>{" "}
                <span className="text-[var(--ink-secondary)]">— {ev.message}</span>
              </div>
              <span className="shrink-0 font-mono text-[10px] text-[var(--ink-muted)]">
                #{ev.id}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {/* Order Summary */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <h2 className="font-display text-lg font-medium text-[var(--ink)]">Items &amp; total</h2>
        <ul className="mt-3 divide-y divide-[var(--border)] text-sm">
          {order.items.map((item) => (
            <li key={item.dish_id} className="flex justify-between py-2">
              <span>
                {item.name} <span className="text-xs text-[var(--ink-muted)]">× {item.quantity}</span>
              </span>
              <span className="font-display tabular-nums">
                {formatInrFromPaise(item.line_total_paise)}
              </span>
            </li>
          ))}
        </ul>
        <div className="mt-3 flex items-baseline justify-between border-t border-[var(--border)] pt-3">
          <span className="text-sm font-semibold">Total paid (simulated)</span>
          <span className="font-display text-xl tabular-nums">
            {formatInrFromPaise(order.total_paise)}
          </span>
        </div>
        {order.delivery_address?.address_line && (
          <p className="mt-3 flex items-center gap-1.5 text-xs text-[var(--ink-secondary)]">
            <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
            {order.delivery_address.address_line}, {order.delivery_address.city}
          </p>
        )}
      </section>
    </div>
  );
}
