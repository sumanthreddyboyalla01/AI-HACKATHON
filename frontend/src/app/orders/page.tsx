"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Clock, Package } from "lucide-react";
import { apiFetch } from "@/lib/client-api";
import { formatInrFromPaise, formatOrderStatus } from "@/lib/format";
import type { OrderResponse } from "@/lib/types";

export default function OrdersPage() {
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<OrderResponse[]>("/api/bff/orders")
      .then(setOrders)
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load orders."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
        Order History
      </p>
      <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
        Your orders
      </h1>
      <p className="mt-1 text-xs text-[var(--ink-muted)]">
        Order progression is simulated on the server and streamed via authenticated SSE.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-6 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-3 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="mt-6 space-y-3" aria-busy="true">
          {[1, 2, 3].map((n) => (
            <div key={n} className="h-24 animate-pulse rounded-lg bg-[var(--surface-muted)]" />
          ))}
        </div>
      ) : orders.length === 0 ? (
        <div className="mt-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-10 text-center">
          <Package className="mx-auto mb-3 h-7 w-7 text-[var(--ink-muted)]" aria-hidden="true" />
          <h2 className="font-display text-xl text-[var(--ink)]">No orders yet</h2>
          <p className="mt-1 text-sm text-[var(--ink-secondary)]">
            Once you preview and confirm an order, it will appear here with live tracking.
          </p>
          <Link
            href="/chat"
            className="mt-5 inline-flex rounded-md bg-[var(--ink)] px-4 py-2 text-sm font-medium text-white hover:bg-[var(--accent)]"
          >
            Start ordering with Genie
          </Link>
        </div>
      ) : (
        <ul className="mt-6 space-y-3">
          {orders.map((order) => (
            <li key={order.order_id}>
              <Link
                href={`/orders/${encodeURIComponent(order.order_id)}`}
                className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 transition-colors hover:border-[var(--border-strong)]"
              >
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-[var(--ink-muted)]">
                      {order.order_number}
                    </span>
                    <span
                      className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                        order.status === "cancelled"
                          ? "bg-[var(--danger-soft)] text-[var(--danger)]"
                          : order.status === "delivered"
                            ? "bg-[var(--safe-soft)] text-[var(--safe)]"
                            : "bg-[var(--accent-soft)] text-[var(--accent)]"
                      }`}
                    >
                      {formatOrderStatus(order.status)}
                    </span>
                  </div>
                  <p className="mt-1 font-display text-lg text-[var(--ink)]">
                    {order.restaurant_name}
                  </p>
                  <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
                    {order.items.map((i) => `${i.name} × ${i.quantity}`).join(", ")}
                  </p>
                </div>
                <div className="flex items-center gap-4">
                  <div className="text-right">
                    <p className="font-display text-lg tabular-nums">
                      {formatInrFromPaise(order.total_paise)}
                    </p>
                    <p className="flex items-center justify-end gap-1 text-xs text-[var(--ink-muted)]">
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {order.eta_minutes}m
                    </p>
                  </div>
                  <ArrowRight className="h-4 w-4 text-[var(--ink-muted)]" aria-hidden="true" />
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
