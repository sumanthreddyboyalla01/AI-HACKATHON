"use client";

import React from "react";
import Link from "next/link";
import { AlertCircle, Clock, Minus, Plus, ShieldCheck, ShoppingBag, Trash2 } from "lucide-react";
import { formatInrFromPaise } from "@/lib/format";
import { useCart } from "./CartProvider";

interface Props {
  compact?: boolean;
  onNavigateCheckout?: () => void;
}

export function CartPanel({ compact = false, onNavigateCheckout }: Props) {
  const { cart, loading, mutating, error, updateQty, removeItem, clearCart, clearError } = useCart();

  if (loading && !cart) {
    return (
      <div className="space-y-3 p-5" aria-busy="true">
        <div className="h-5 w-28 animate-pulse rounded bg-[var(--surface-muted)]" />
        <div className="h-16 w-full animate-pulse rounded bg-[var(--surface-muted)]" />
        <div className="h-10 w-full animate-pulse rounded bg-[var(--surface-muted)]" />
      </div>
    );
  }

  const isEmpty = !cart || cart.items.length === 0;
  const budgetRatio =
    cart?.budget_paise && cart.budget_paise > 0
      ? Math.min(100, Math.round((cart.total_paise / cart.budget_paise) * 100))
      : null;

  return (
    <aside
      aria-label="Live cart"
      className={`flex h-full flex-col bg-[var(--surface)] ${compact ? "" : "border-l border-[var(--border)]"}`}
    >
      <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-4">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          <h2 className="font-display text-lg font-medium text-[var(--ink)]">Your Cart</h2>
        </div>
        {!isEmpty && (
          <button
            type="button"
            disabled={mutating}
            onClick={() => void clearCart()}
            className="text-xs text-[var(--ink-muted)] transition-colors hover:text-[var(--danger)] disabled:opacity-50"
          >
            Clear
          </button>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="mx-4 mt-3 flex items-start justify-between gap-2 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={clearError}
            className="shrink-0 font-semibold underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {isEmpty ? (
        <div className="flex flex-1 flex-col items-center justify-center px-6 py-12 text-center">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-[var(--surface-muted)]">
            <ShoppingBag className="h-5 w-5 text-[var(--ink-muted)]" aria-hidden="true" />
          </div>
          <p className="font-display text-base text-[var(--ink)]">Cart is empty</p>
          <p className="mt-1 max-w-[220px] text-xs text-[var(--ink-secondary)]">
            Ask Genie for a meal or pick a dish from Browse to build your order.
          </p>
          <Link
            href="/browse"
            className="mt-4 inline-flex items-center rounded-md border border-[var(--border-strong)] px-3.5 py-2 text-xs font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-muted)]"
          >
            Browse restaurants
          </Link>
        </div>
      ) : (
        <>
          {cart.restaurant && (
            <div className="border-b border-[var(--border)] px-5 py-3">
              <div className="flex items-center justify-between gap-2">
                <p className="truncate text-sm font-semibold text-[var(--ink)]">
                  {cart.restaurant.name}
                </p>
                <span
                  className={`shrink-0 text-[11px] font-medium ${
                    cart.restaurant.is_open ? "text-[var(--safe)]" : "text-[var(--danger)]"
                  }`}
                >
                  {cart.restaurant.is_open ? "Open" : "Closed"}
                </span>
              </div>
              {cart.eta_minutes !== null && (
                <p className="mt-0.5 flex items-center gap-1.5 text-xs text-[var(--ink-secondary)]">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  Est. {cart.eta_minutes} min · {cart.restaurant.city}
                </p>
              )}
            </div>
          )}

          <ul className="flex-1 divide-y divide-[var(--border)] overflow-y-auto px-5 py-2">
            {cart.items.map((item) => (
              <li key={item.dish_id} className="py-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-[var(--ink)]">{item.name}</p>
                    <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
                      {formatInrFromPaise(item.unit_price_paise)} each
                      {item.jain_friendly ? " · Jain" : ""}
                    </p>
                    {item.advisory_notes.length > 0 && (
                      <p className="mt-1 text-[11px] text-[var(--warn)]">
                        {item.advisory_notes[0]}
                      </p>
                    )}
                  </div>
                  <p className="shrink-0 font-display text-sm font-medium text-[var(--ink)]">
                    {formatInrFromPaise(item.line_total_paise)}
                  </p>
                </div>

                <div className="mt-2.5 flex items-center justify-between">
                  <div className="inline-flex items-center rounded-md border border-[var(--border)] bg-[var(--bg)]">
                    <button
                      type="button"
                      disabled={mutating}
                      aria-label={`Decrease quantity of ${item.name}`}
                      onClick={() =>
                        void (item.quantity <= 1
                          ? removeItem(item.dish_id)
                          : updateQty(item.dish_id, item.quantity - 1))
                      }
                      className="flex h-7 w-7 items-center justify-center text-[var(--ink-secondary)] hover:text-[var(--ink)] disabled:opacity-40"
                    >
                      <Minus className="h-3.5 w-3.5" />
                    </button>
                    <span className="min-w-7 text-center text-xs font-semibold tabular-nums">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={mutating || item.quantity >= 50}
                      aria-label={`Increase quantity of ${item.name}`}
                      onClick={() => void updateQty(item.dish_id, item.quantity + 1)}
                      className="flex h-7 w-7 items-center justify-center text-[var(--ink-secondary)] hover:text-[var(--ink)] disabled:opacity-40"
                    >
                      <Plus className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <button
                    type="button"
                    disabled={mutating}
                    aria-label={`Remove ${item.name}`}
                    onClick={() => void removeItem(item.dish_id)}
                    className="inline-flex h-7 w-7 items-center justify-center rounded text-[var(--ink-muted)] hover:bg-[var(--danger-soft)] hover:text-[var(--danger)] disabled:opacity-40"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </li>
            ))}
          </ul>

          <div className="space-y-3 border-t border-[var(--border)] bg-[var(--bg)]/60 px-5 py-4">
            {budgetRatio !== null && cart.budget_paise !== null && (
              <div>
                <div className="mb-1 flex items-center justify-between text-[11px]">
                  <span className="text-[var(--ink-secondary)]">Budget usage</span>
                  <span
                    className={`font-medium tabular-nums ${
                      cart.exceeds_budget ? "text-[var(--warn)]" : "text-[var(--safe)]"
                    }`}
                  >
                    {formatInrFromPaise(cart.total_paise)} / {formatInrFromPaise(cart.budget_paise)}
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--surface-muted)]">
                  <div
                    className={`h-full transition-all ${
                      cart.exceeds_budget ? "bg-[var(--warn)]" : "bg-[var(--safe)]"
                    }`}
                    style={{ width: `${budgetRatio}%` }}
                  />
                </div>
              </div>
            )}

            {(cart.exceeds_budget || cart.requires_big_order_ack) && (
              <div className="flex items-start gap-2 rounded-md border border-[var(--warn)]/30 bg-[var(--warn-soft)] px-3 py-2 text-[11px] text-[var(--warn)]">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>
                  {cart.exceeds_budget && "Exceeds saved budget (separate one-time override required). "}
                  {cart.requires_big_order_ack &&
                    `Above ${formatInrFromPaise(cart.big_order_threshold_paise)} (extra acknowledgement required).`}
                </span>
              </div>
            )}

            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs text-[var(--ink-secondary)]">
                <span>Subtotal (authoritative)</span>
                <span className="tabular-nums">{formatInrFromPaise(cart.subtotal_paise)}</span>
              </div>
              <div className="flex items-baseline justify-between">
                <span className="text-sm font-semibold text-[var(--ink)]">Total</span>
                <span className="font-display text-xl font-medium tabular-nums text-[var(--ink)]">
                  {formatInrFromPaise(cart.total_paise)}
                </span>
              </div>
              <p className="text-[11px] text-[var(--ink-muted)]">
                Exact sum of authoritative dish prices. No added delivery fee or GST.
              </p>
            </div>

            <Link
              href="/checkout"
              onClick={onNavigateCheckout}
              className="flex w-full items-center justify-center gap-2 rounded-md bg-[var(--accent)] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent-hover)]"
            >
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              Review & Checkout
            </Link>
          </div>
        </>
      )}
    </aside>
  );
}
