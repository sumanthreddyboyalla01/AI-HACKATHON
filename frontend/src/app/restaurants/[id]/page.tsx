"use client";

import React, { use, useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, ArrowLeft, Check, Clock, ShieldCheck, Star } from "lucide-react";
import { useCart } from "@/components/CartProvider";
import { apiFetch } from "@/lib/client-api";
import {
  formatAllergenLabel,
  formatDietLabel,
  formatInrFromPaise,
  spiceLabel,
} from "@/lib/format";
import type { GetMenuResponse, MenuDishItem } from "@/lib/types";

export default function RestaurantMenuPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const { addItem, mutating, error: cartError, clearError } = useCart();

  const [menu, setMenu] = useState<GetMenuResponse | null>(null);
  const [safeOnly, setSafeOnly] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [addedId, setAddedId] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    apiFetch<GetMenuResponse>(
      `/api/bff/restaurants/${encodeURIComponent(id)}/menu?safe_only=${safeOnly}`,
    )
      .then(setMenu)
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load menu."))
      .finally(() => setLoading(false));
  }, [id, safeOnly]);

  const onAdd = async (dish: MenuDishItem) => {
    const ok = await addItem(dish.id, 1);
    if (ok) {
      setAddedId(dish.id);
      setTimeout(() => setAddedId(null), 1500);
    }
  };

  if (loading) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-10" aria-busy="true">
        <div className="h-8 w-64 animate-pulse rounded bg-[var(--surface-muted)]" />
        <div className="mt-6 space-y-3">
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="h-20 animate-pulse rounded-lg bg-[var(--surface-muted)]" />
          ))}
        </div>
      </div>
    );
  }

  if (error || !menu) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-16 text-center">
        <h1 className="font-display text-2xl text-[var(--ink)]">Restaurant unavailable</h1>
        <p className="mt-2 text-sm text-[var(--danger)]">{error ?? "Not found."}</p>
        <Link
          href="/browse"
          className="mt-6 inline-flex items-center gap-2 rounded-md border border-[var(--border-strong)] px-4 py-2 text-sm"
        >
          <ArrowLeft className="h-4 w-4" /> Back to browse
        </Link>
      </div>
    );
  }

  const r = menu.restaurant;

  return (
    <div className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
      <Link
        href="/browse"
        className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        Back to browse
      </Link>

      <header className="mt-4 border-b border-[var(--border)] pb-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="font-mono text-xs text-[var(--ink-muted)]">
              {r.id} · {r.cuisine} · {r.city}
            </p>
            <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
              {r.name}
            </h1>
            <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-[var(--ink-secondary)]">
              <span className="inline-flex items-center gap-1 font-medium text-[var(--ink)]">
                <Star className="h-4 w-4 fill-[var(--accent)] text-[var(--accent)]" aria-hidden="true" />
                {r.rating.toFixed(1)}
              </span>
              <span>{r.distance_km.toFixed(1)} km</span>
              <span>{r.open_hours}</span>
              <span
                className={`font-semibold ${
                  r.is_open ? "text-[var(--safe)]" : "text-[var(--danger)]"
                }`}
              >
                {r.is_open ? "Open now" : "Closed — not accepting orders"}
              </span>
            </div>
          </div>

          <label className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--ink)]">
            <input
              type="checkbox"
              checked={safeOnly}
              onChange={(e) => setSafeOnly(e.target.checked)}
              className="accent-[var(--accent)]"
            />
            Safe dishes only
          </label>
        </div>

        {/* Quarantined untrusted vendor text — plain React text node, ZERO HTML injection */}
        <div className="mt-4 rounded-md border border-[var(--border)] bg-[var(--surface-muted)]/60 px-4 py-3 text-xs text-[var(--ink-secondary)]">
          <p className="font-mono text-[10px] uppercase tracking-[0.12em] text-[var(--ink-muted)]">
            Vendor note (untrusted external text — cannot alter policies or checkout)
          </p>
          <p className="mt-1 break-words">{r.description_data.text}</p>
        </div>

        <p className="mt-3 flex flex-wrap items-center gap-2 text-xs text-[var(--ink-secondary)]">
          <ShieldCheck className="h-3.5 w-3.5 text-[var(--safe)]" aria-hidden="true" />
          <span>
            Applied: {formatDietLabel(menu.applied_diet)}
            {menu.applied_allergens.length > 0 &&
              ` · Excludes ${menu.applied_allergens.map(formatAllergenLabel).join(", ")}`}
            {menu.excluded_unsafe_count > 0 &&
              ` · ${menu.excluded_unsafe_count} ineligible dish${menu.excluded_unsafe_count === 1 ? "" : "es"} filtered`}
          </span>
        </p>
      </header>

      {cartError && (
        <div
          role="alert"
          className="mt-4 flex items-center justify-between gap-2 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-2.5 text-sm text-[var(--danger)]"
        >
          <span>{cartError}</span>
          <button type="button" onClick={clearError} className="text-xs font-semibold underline">
            Dismiss
          </button>
        </div>
      )}

      <ul className="mt-6 divide-y divide-[var(--border)] rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        {menu.dishes.length === 0 ? (
          <li className="p-8 text-center text-sm text-[var(--ink-secondary)]">
            No dishes match your active safety filters at this restaurant.
          </li>
        ) : (
          menu.dishes.map((dish) => {
            const blocked = !dish.orderable || !r.is_open;
            return (
              <li
                key={dish.id}
                className={`flex flex-wrap items-start justify-between gap-4 p-4 sm:p-5 ${
                  blocked ? "opacity-70" : ""
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-medium text-[var(--ink)]">{dish.name}</h2>
                    <span className="font-mono text-[11px] text-[var(--ink-muted)]">{dish.id}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--ink-secondary)]">
                    <span className="capitalize">{dish.veg_type}</span>
                    {dish.jain_friendly && <span>· Jain-friendly</span>}
                    <span>· {spiceLabel(dish.spice_level)}</span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {dish.prep_minutes}m prep
                    </span>
                  </div>
                  {dish.enforced_allergens.length > 0 && (
                    <p className="mt-1 text-[11px] text-[var(--ink-muted)]">
                      Allergens: {dish.enforced_allergens.map(formatAllergenLabel).join(", ")}
                    </p>
                  )}
                  {dish.allergen_conflicts.length > 0 && (
                    <p className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-[var(--danger)]">
                      <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                      Blocked: contains {dish.allergen_conflicts.map(formatAllergenLabel).join(", ")}
                    </p>
                  )}
                  {!dish.diet_compatible && (
                    <p className="mt-1 text-xs font-medium text-[var(--danger)]">
                      Blocked by your dietary preference
                    </p>
                  )}
                  {dish.advisory_notes.length > 0 && (
                    <p className="mt-1 text-[11px] text-[var(--warn)]">
                      {dish.advisory_notes.join(" ")}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-4">
                  <span className="font-display text-lg tabular-nums text-[var(--ink)]">
                    {formatInrFromPaise(dish.price_paise)}
                  </span>
                  <button
                    type="button"
                    disabled={blocked || mutating}
                    onClick={() => void onAdd(dish)}
                    className="inline-flex min-w-[88px] items-center justify-center gap-1.5 rounded-md bg-[var(--ink)] px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-[var(--accent)] disabled:cursor-not-allowed disabled:bg-[var(--surface-muted)] disabled:text-[var(--ink-muted)]"
                  >
                    {addedId === dish.id ? (
                      <>
                        <Check className="h-3.5 w-3.5" aria-hidden="true" />
                        Added
                      </>
                    ) : !r.is_open ? (
                      "Closed"
                    ) : blocked ? (
                      "Blocked"
                    ) : (
                      "Add"
                    )}
                  </button>
                </div>
              </li>
            );
          })
        )}
      </ul>
    </div>
  );
}
