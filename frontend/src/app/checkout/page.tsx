"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Lock,
  MapPin,
  ShieldCheck,
} from "lucide-react";
import { useCart } from "@/components/CartProvider";
import { apiFetch } from "@/lib/client-api";
import { formatInrFromPaise } from "@/lib/format";
import type { OrderResponse, PublicPreviewOrder, UserAddress } from "@/lib/types";

export default function CheckoutPage() {
  const router = useRouter();
  const { cart, loading: cartLoading, refreshCart } = useCart();

  const [addresses, setAddresses] = useState<UserAddress[]>([]);
  const [selectedAddressId, setSelectedAddressId] = useState<string>("");
  const [preview, setPreview] = useState<PublicPreviewOrder | null>(null);
  const [budgetOverrideDone, setBudgetOverrideDone] = useState(false);
  const [highValueAckDone, setHighValueAckDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [staleWarning, setStaleWarning] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<UserAddress[]>("/api/bff/me/addresses")
      .then((list) => {
        setAddresses(list);
        const def = list.find((a) => a.is_default) ?? list[0];
        if (def) setSelectedAddressId(def.id);
      })
      .catch(() => undefined);
  }, []);

  // Invalidate preview visibly if server cart version or address changes
  useEffect(() => {
    if (preview && cart && preview.cart_version !== cart.cart_version) {
      setPreview(null);
      setBudgetOverrideDone(false);
      setHighValueAckDone(false);
      setStaleWarning("Your cart changed. Please generate a fresh preview before ordering.");
    }
  }, [cart, preview]);

  const generatePreview = async () => {
    setBusy(true);
    setError(null);
    setStaleWarning(null);
    setBudgetOverrideDone(false);
    setHighValueAckDone(false);
    try {
      const p = await apiFetch<PublicPreviewOrder>("/api/bff/orders/preview", {
        method: "POST",
        body: JSON.stringify(
          selectedAddressId ? { address_id: selectedAddressId } : {},
        ),
      });
      setPreview(p);
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : "Could not generate preview.");
    } finally {
      setBusy(false);
    }
  };

  const approveBudgetOverride = async () => {
    if (!preview) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/api/bff/orders/authorize-budget-override", {
        method: "POST",
        body: JSON.stringify({
          max_authorized_paise: preview.total_paise,
          explicit_acknowledgement: true,
        }),
      });
      setBudgetOverrideDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Budget override failed.");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  };

  const acknowledgeHighValue = async () => {
    if (!preview) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/api/bff/orders/acknowledge-high-value", {
        method: "POST",
        body: JSON.stringify({ explicit_acknowledgement: true }),
      });
      setHighValueAckDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "High-value acknowledgement failed.");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  };

  const placeOrder = async () => {
    if (!preview) return;
    setBusy(true);
    setError(null);
    try {
      const order = await apiFetch<OrderResponse>("/api/bff/orders", {
        method: "POST",
        body: JSON.stringify({}),
      });
      setPreview(null);
      await refreshCart();
      router.push(`/orders/${encodeURIComponent(order.order_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not place order.");
      setPreview(null);
      setBudgetOverrideDone(false);
      setHighValueAckDone(false);
      await refreshCart();
    } finally {
      setBusy(false);
    }
  };

  const needsBudgetStep =
    Boolean(preview?.requires_budget_override) &&
    !preview?.budget_override_authorized &&
    !budgetOverrideDone;
  const needsHighValueStep =
    Boolean(preview?.requires_big_order_ack) && !preview?.big_order_acked && !highValueAckDone;

  if (cartLoading && !cart) {
    return <div className="mx-auto max-w-3xl p-8 text-sm text-[var(--ink-muted)]">Loading cart...</div>;
  }

  if (!cart || cart.items.length === 0) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-16 text-center">
        <h1 className="font-display text-3xl text-[var(--ink)]">Your cart is empty</h1>
        <p className="mt-2 text-sm text-[var(--ink-secondary)]">
          Add eligible dishes from Browse or ask Genie to build your meal.
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <Link
            href="/chat"
            className="rounded-md bg-[var(--ink)] px-4 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent)]"
          >
            Ask Genie
          </Link>
          <Link
            href="/browse"
            className="rounded-md border border-[var(--border-strong)] px-4 py-2.5 text-sm font-medium text-[var(--ink)]"
          >
            Browse catalog
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6 lg:py-12">
      <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
        Server-Verified Checkout
      </p>
      <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
        Review &amp; confirm
      </h1>
      <p className="mt-2 text-sm text-[var(--ink-secondary)]">
        Every approval step is distinct and enforced by the backend using HttpOnly single-use
        confirmations. Final total equals the exact sum of authoritative dish prices.
      </p>

      {staleWarning && (
        <div
          role="alert"
          className="mt-5 flex items-start gap-2 rounded-md border border-[var(--warn)]/40 bg-[var(--warn-soft)] px-4 py-3 text-sm text-[var(--warn)]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{staleWarning}</span>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mt-5 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-3 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      {/* Delivery Address Selection */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <div className="flex items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 font-display text-lg font-medium text-[var(--ink)]">
            <MapPin className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            Delivery address
          </h2>
          <Link href="/profile" className="text-xs text-[var(--accent)] underline underline-offset-2">
            Manage addresses
          </Link>
        </div>

        <select
          aria-label="Select delivery address"
          value={selectedAddressId}
          onChange={(e) => {
            setSelectedAddressId(e.target.value);
            if (preview) {
              setPreview(null);
              setBudgetOverrideDone(false);
              setHighValueAckDone(false);
              setStaleWarning("Address changed. Generate a fresh preview to update ETA.");
            }
          }}
          className="mt-3 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm"
        >
          {addresses.map((a) => (
            <option key={a.id} value={a.id}>
              {a.label} — {a.address_line}, {a.city}
            </option>
          ))}
        </select>
      </section>

      {/* Authoritative Cart Items */}
      <section className="mt-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <div className="flex items-center justify-between border-b border-[var(--border)] pb-3">
          <div>
            <h2 className="font-display text-lg font-medium text-[var(--ink)]">
              {cart.restaurant?.name}
            </h2>
            <p className="text-xs text-[var(--ink-muted)]">Cart version {cart.cart_version}</p>
          </div>
          {cart.eta_minutes !== null && (
            <span className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-secondary)]">
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              Est. {cart.eta_minutes} min
            </span>
          )}
        </div>

        <ul className="divide-y divide-[var(--border)]">
          {cart.items.map((item) => (
            <li key={item.dish_id} className="flex items-center justify-between py-3 text-sm">
              <div>
                <span className="font-medium text-[var(--ink)]">{item.name}</span>
                <span className="ml-2 text-xs text-[var(--ink-muted)]">× {item.quantity}</span>
              </div>
              <span className="font-display tabular-nums">
                {formatInrFromPaise(item.line_total_paise)}
              </span>
            </li>
          ))}
        </ul>

        <div className="mt-3 flex items-baseline justify-between border-t border-[var(--border)] pt-3">
          <span className="text-sm font-semibold text-[var(--ink)]">Authoritative total</span>
          <span className="font-display text-2xl tabular-nums text-[var(--ink)]">
            {formatInrFromPaise(cart.total_paise)}
          </span>
        </div>
      </section>

      {/* Explicit Multi-Stage Approval Flow */}
      <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        {!preview ? (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-lg font-medium text-[var(--ink)]">
                Step 1 · Generate preview
              </h2>
              <p className="mt-1 text-xs text-[var(--ink-secondary)]">
                Locks your cart snapshot, ETA, safety checks, and budget requirements. Does not
                place an order.
              </p>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void generatePreview()}
              className="rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent)] disabled:opacity-50"
            >
              {busy ? "Checking..." : "Generate order preview"}
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-[var(--safe)]">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                Preview verified · ETA {preview.eta_minutes} min
              </div>
              <button
                type="button"
                onClick={() => {
                  setPreview(null);
                  setBudgetOverrideDone(false);
                  setHighValueAckDone(false);
                }}
                className="text-xs text-[var(--ink-muted)] underline"
              >
                Cancel preview
              </button>
            </div>

            <div className="grid gap-2 text-xs text-[var(--ink-secondary)] sm:grid-cols-2">
              <p>
                Deliver to: <strong className="text-[var(--ink)]">{preview.delivery_address.address_line}</strong>
              </p>
              <p>
                Total: <strong className="text-[var(--ink)]">{formatInrFromPaise(preview.total_paise)}</strong>
              </p>
              <p>Restaurant open: {preview.policy_checks.restaurant_open ? "Yes" : "No"}</p>
              <p>
                Diet &amp; allergen checks:{" "}
                {preview.policy_checks.diet_ok && preview.policy_checks.allergen_ok
                  ? "Passed"
                  : "Blocked"}
              </p>
            </div>

            {/* Stage A: One-time Budget Override */}
            {preview.requires_budget_override && (
              <div className="rounded-md border border-[var(--warn)]/40 bg-[var(--warn-soft)] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-semibold text-[var(--warn)]">
                      Separate approval: One-time budget override
                    </p>
                    <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
                      This order ({formatInrFromPaise(preview.total_paise)}) exceeds your saved
                      budget ({formatInrFromPaise(preview.effective_budget_paise)}). Approving here
                      applies to this cart only and does not change your profile budget.
                    </p>
                  </div>
                  {budgetOverrideDone || preview.budget_override_authorized ? (
                    <span className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--safe)]">
                      <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                      Approved
                    </span>
                  ) : (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void approveBudgetOverride()}
                      className="rounded-md bg-[var(--warn)] px-3.5 py-2 text-xs font-medium text-white disabled:opacity-50"
                    >
                      Approve one-time override
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Stage B: High-Value >₹2,000 Acknowledgement */}
            {preview.requires_big_order_ack && (
              <div className="rounded-md border border-[var(--warn)]/40 bg-[var(--warn-soft)] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-semibold text-[var(--warn)]">
                      Separate approval: High-value order ({formatInrFromPaise(preview.total_paise)})
                    </p>
                    <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
                      Orders above {formatInrFromPaise(preview.big_order_threshold_paise)} require
                      an explicit second acknowledgement before checkout.
                    </p>
                  </div>
                  {highValueAckDone || preview.big_order_acked ? (
                    <span className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--safe)]">
                      <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                      Acknowledged
                    </span>
                  ) : (
                    <button
                      type="button"
                      disabled={busy || needsBudgetStep}
                      onClick={() => void acknowledgeHighValue()}
                      className="rounded-md bg-[var(--warn)] px-3.5 py-2 text-xs font-medium text-white disabled:opacity-40"
                    >
                      Acknowledge &gt;₹2,000 order
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Stage C: Final Explicit Order Confirmation */}
            <div className="flex flex-wrap items-center justify-between gap-4 border-t border-[var(--border)] pt-4">
              <p className="flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
                <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                Single-use confirmation stays in an HttpOnly cookie.
              </p>
              <button
                type="button"
                disabled={busy || needsBudgetStep || needsHighValueStep}
                onClick={() => void placeOrder()}
                className="rounded-md bg-[var(--accent)] px-6 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-40"
              >
                {busy
                  ? "Placing order..."
                  : `Confirm & place order (${formatInrFromPaise(preview.total_paise)})`}
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
