"use client";

import React, { useCallback, useEffect, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { Clock, RotateCcw, Search, ShieldCheck, Star } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { useCart } from "@/components/CartProvider";
import { ContextCard } from "@/components/ContextCard";
import { ApiClientError, apiFetch } from "@/lib/client-api";
import {
  formatAllergenLabel,
  formatDietLabel,
  formatInrFromPaise,
  getIllustrativeImageForCuisine,
  spiceLabel,
} from "@/lib/format";
import type {
  DerivedPreferences,
  DietType,
  SearchRestaurantsResponse,
} from "@/lib/types";

const CUISINES = [
  "",
  "South Indian",
  "North Indian",
  "Biryani",
  "Chinese",
  "Street Food",
  "Desserts",
];

export default function BrowsePage() {
  const { profile, markSessionExpired } = useAuth();
  const { addItem, mutating } = useCart();

  const [query, setQuery] = useState("");
  const [cuisine, setCuisine] = useState("");
  const [diet, setDiet] = useState<"" | DietType>("");
  const [maxPrice, setMaxPrice] = useState("");
  const [minRating, setMinRating] = useState("");
  const [maxEta, setMaxEta] = useState("");
  const [minSpice, setMinSpice] = useState("");
  const [openOnly, setOpenOnly] = useState(true);
  const [sortBy, setSortBy] = useState<"rating" | "eta" | "price" | "distance">("rating");

  const [data, setData] = useState<SearchRestaurantsResponse | null>(null);
  const [prefs, setPrefs] = useState<DerivedPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [addedDishId, setAddedDishId] = useState<string | null>(null);

  const runSearch = useCallback(async () => {
    setLoading(true);
    setError(null);
    const qs = new URLSearchParams();
    if (query.trim()) qs.set("query", query.trim());
    if (cuisine) qs.set("cuisine", cuisine);
    if (diet) qs.set("diet", diet);
    if (maxPrice.trim()) qs.set("max_price_inr", maxPrice.trim());
    if (minRating.trim()) qs.set("min_rating", minRating.trim());
    if (maxEta.trim()) qs.set("max_eta_minutes", maxEta.trim());
    if (minSpice.trim()) qs.set("min_spice_level", minSpice.trim());
    qs.set("open_only", String(openOnly));
    qs.set("sort_by", sortBy);
    qs.set("limit", "24");

    try {
      const res = await apiFetch<SearchRestaurantsResponse>(
        `/api/bff/restaurants?${qs.toString()}`,
      );
      setData(res);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) markSessionExpired();
      setError(err instanceof Error ? err.message : "Failed to load restaurants.");
    } finally {
      setLoading(false);
    }
  }, [query, cuisine, diet, maxPrice, minRating, maxEta, minSpice, openOnly, sortBy, markSessionExpired]);

  useEffect(() => {
    if (!profile) return;
    void runSearch();
    void apiFetch<DerivedPreferences>("/api/bff/me/preferences/derived")
      .then(setPrefs)
      .catch(() => undefined);
  }, [profile, runSearch]);

  const resetFilters = () => {
    setQuery("");
    setCuisine("");
    setDiet("");
    setMaxPrice("");
    setMinRating("");
    setMaxEta("");
    setMinSpice("");
    setOpenOnly(true);
    setSortBy("rating");
  };

  const handleQuickAdd = async (dishId: string) => {
    const ok = await addItem(dishId, 1);
    if (ok) {
      setAddedDishId(dishId);
      setTimeout(() => setAddedDishId(null), 1600);
    }
  };

  return (
    <div className="mx-auto max-w-[1280px] px-4 py-8 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-6">
        <div>
          <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
            Live Catalog · {profile?.city ?? "India"}
          </p>
          <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
            Browse restaurants
          </h1>
          {profile && (
            <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[var(--ink-secondary)]">
              <ShieldCheck className="h-3.5 w-3.5 text-[var(--safe)]" aria-hidden="true" />
              <span>Filtered for {formatDietLabel(profile.diet)}</span>
              {profile.allergens.length > 0 && (
                <span>· Excludes {profile.allergens.map(formatAllergenLabel).join(", ")}</span>
              )}
              {profile.budget_paise != null && (
                <span>· Budget {formatInrFromPaise(profile.budget_paise)}</span>
              )}
            </p>
          )}
        </div>
        <p className="text-[11px] text-[var(--ink-muted)]">
          Photos are illustrative. Prices &amp; ratings come directly from the catalog API.
        </p>
      </div>

      <div className="mt-6">
        <ContextCard />
      </div>

      {/* Derived preference memory (only when user has real past orders) */}
      {prefs && prefs.order_count > 0 && prefs.top_dishes.length > 0 && (
        <section className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-base font-medium text-[var(--ink)]">
              Reorder from your history ({prefs.order_count} past order
              {prefs.order_count === 1 ? "" : "s"})
            </h2>
            {prefs.avg_order_paise != null && (
              <span className="text-xs text-[var(--ink-muted)]">
                Avg {formatInrFromPaise(prefs.avg_order_paise)}
              </span>
            )}
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {prefs.top_dishes.slice(0, 4).map((d) => (
              <button
                key={d.dish_id}
                type="button"
                disabled={mutating}
                onClick={() => void handleQuickAdd(d.dish_id)}
                className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:border-[var(--accent)] hover:text-[var(--accent)] disabled:opacity-50"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                {d.name}
                <span className="text-[var(--ink-muted)]">({d.count}×)</span>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Search & Filter Bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void runSearch();
        }}
        className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4"
      >
        <div className="grid gap-3 md:grid-cols-12">
          <div className="relative md:col-span-4">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-muted)]"
              aria-hidden="true"
            />
            <input
              type="search"
              aria-label="Search dish or restaurant"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Dish or restaurant (e.g. Masala Dosa)..."
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] py-2 pl-9 pr-3 text-sm text-[var(--ink)] placeholder:text-[var(--ink-muted)]"
            />
          </div>

          <select
            aria-label="Cuisine filter"
            value={cuisine}
            onChange={(e) => setCuisine(e.target.value)}
            className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-sm md:col-span-2"
          >
            <option value="">All cuisines</option>
            {CUISINES.filter(Boolean).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>

          <select
            aria-label="Diet filter"
            value={diet}
            onChange={(e) => setDiet(e.target.value as "" | DietType)}
            className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-sm md:col-span-2"
          >
            <option value="">Profile diet</option>
            <option value="veg">Vegetarian</option>
            <option value="jain">Jain</option>
            <option value="eggetarian">Eggetarian</option>
            <option value="nonveg">Non-veg</option>
          </select>

          <select
            aria-label="Sort by"
            value={sortBy}
            onChange={(e) =>
              setSortBy(e.target.value as "rating" | "eta" | "price" | "distance")
            }
            className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-sm md:col-span-2"
          >
            <option value="rating">Top rated</option>
            <option value="eta">Fastest ETA</option>
            <option value="price">Lowest price</option>
            <option value="distance">Nearest</option>
          </select>

          <button
            type="submit"
            className="rounded-md bg-[var(--ink)] px-4 py-2 text-sm font-medium text-white hover:bg-[var(--accent)] md:col-span-2"
          >
            Apply filters
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-[var(--border)] pt-3 text-xs">
          <label className="flex items-center gap-1.5 text-[var(--ink-secondary)]">
            Max ₹
            <input
              type="number"
              min={1}
              value={maxPrice}
              onChange={(e) => setMaxPrice(e.target.value)}
              placeholder="Any"
              className="w-20 rounded border border-[var(--border-strong)] bg-[var(--bg)] px-2 py-1 text-xs"
            />
          </label>
          <label className="flex items-center gap-1.5 text-[var(--ink-secondary)]">
            Min rating
            <input
              type="number"
              min={0}
              max={5}
              step={0.1}
              value={minRating}
              onChange={(e) => setMinRating(e.target.value)}
              placeholder="0"
              className="w-16 rounded border border-[var(--border-strong)] bg-[var(--bg)] px-2 py-1 text-xs"
            />
          </label>
          <label className="flex items-center gap-1.5 text-[var(--ink-secondary)]">
            Max ETA (m)
            <input
              type="number"
              min={1}
              max={180}
              value={maxEta}
              onChange={(e) => setMaxEta(e.target.value)}
              placeholder="Any"
              className="w-16 rounded border border-[var(--border-strong)] bg-[var(--bg)] px-2 py-1 text-xs"
            />
          </label>
          <label className="flex items-center gap-1.5 text-[var(--ink-secondary)]">
            Min spice
            <select
              value={minSpice}
              onChange={(e) => setMinSpice(e.target.value)}
              className="rounded border border-[var(--border-strong)] bg-[var(--bg)] px-2 py-1 text-xs"
            >
              <option value="">Any</option>
              <option value="1">1+</option>
              <option value="2">2+</option>
              <option value="3">3+ (Spicy)</option>
              <option value="4">4+</option>
            </select>
          </label>
          <label className="inline-flex items-center gap-1.5 text-[var(--ink-secondary)]">
            <input
              type="checkbox"
              checked={openOnly}
              onChange={(e) => setOpenOnly(e.target.checked)}
              className="rounded accent-[var(--accent)]"
            />
            Open only
          </label>
          <button
            type="button"
            onClick={resetFilters}
            className="ml-auto text-[var(--accent)] underline underline-offset-2"
          >
            Reset
          </button>
        </div>
      </form>

      {/* Error State */}
      {error && (
        <div
          role="alert"
          className="mt-6 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-3 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      {/* Results */}
      {loading ? (
        <div className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true">
          {[1, 2, 3, 4, 5, 6].map((n) => (
            <div
              key={n}
              className="h-72 animate-pulse rounded-lg border border-[var(--border)] bg-[var(--surface-muted)]"
            />
          ))}
        </div>
      ) : data && data.restaurants.length === 0 ? (
        <div className="mt-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-8 text-center">
          <h2 className="font-display text-xl text-[var(--ink)]">
            No matching restaurants found
          </h2>
          <p className="mt-2 text-sm text-[var(--ink-secondary)]">
            Try relaxing your spice, price, or cuisine filter — your saved diet and allergen
            exclusions remain strictly enforced.
          </p>
          {data.suggested_safe_alternatives && data.suggested_safe_alternatives.length > 0 && (
            <div className="mx-auto mt-6 max-w-xl text-left">
              <p className="mb-2 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--accent)]">
                Safe alternatives in {data.city}
              </p>
              <ul className="divide-y divide-[var(--border)] rounded-md border border-[var(--border)]">
                {data.suggested_safe_alternatives.map((alt) => (
                  <li
                    key={alt.dish_id}
                    className="flex items-center justify-between gap-3 px-4 py-3 text-sm"
                  >
                    <div>
                      <p className="font-medium text-[var(--ink)]">{alt.dish_name}</p>
                      <p className="text-xs text-[var(--ink-muted)]">
                        {alt.restaurant_name} · {alt.cuisine} · {spiceLabel(alt.spice_level)}
                      </p>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="font-display text-sm">
                        {formatInrFromPaise(alt.price_paise)}
                      </span>
                      <button
                        type="button"
                        disabled={mutating}
                        onClick={() => void handleQuickAdd(alt.dish_id)}
                        className="rounded-md bg-[var(--ink)] px-3 py-1.5 text-xs font-medium text-white hover:bg-[var(--accent)]"
                      >
                        {addedDishId === alt.dish_id ? "Added" : "Add"}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <div className="mt-6">
          <p className="mb-4 text-xs text-[var(--ink-muted)]">
            Showing {data?.restaurants.length ?? 0} of {data?.total_matches ?? 0} eligible
            restaurants
          </p>
          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {data?.restaurants.map((rest, idx) => {
              const img = getIllustrativeImageForCuisine(rest.cuisine);
              return (
                <article
                  key={rest.id}
                  className="flex flex-col overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)] transition-colors hover:border-[var(--border-strong)]"
                >
                  <Link href={`/restaurants/${encodeURIComponent(rest.id)}`} className="block">
                    <div className="relative aspect-[16/9] w-full bg-[var(--surface-muted)]">
                      <Image
                        src={img.src}
                        alt={img.alt}
                        fill
                        priority={idx < 6}
                        className="object-cover"
                      />
                    </div>
                  </Link>
                  <div className="flex flex-1 flex-col p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <Link
                          href={`/restaurants/${encodeURIComponent(rest.id)}`}
                          className="font-display text-lg font-medium text-[var(--ink)] hover:text-[var(--accent)]"
                        >
                          {rest.name}
                        </Link>
                        <p className="text-xs text-[var(--ink-muted)]">
                          {rest.cuisine} · {rest.distance_km.toFixed(1)} km
                        </p>
                      </div>
                      <span className="inline-flex shrink-0 items-center gap-1 rounded bg-[var(--surface-muted)] px-2 py-0.5 text-xs font-semibold tabular-nums">
                        <Star className="h-3 w-3 fill-[var(--accent)] text-[var(--accent)]" aria-hidden="true" />
                        {rest.rating.toFixed(1)}
                      </span>
                    </div>

                    <div className="mt-2 flex items-center gap-3 text-xs text-[var(--ink-secondary)]">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                        {rest.eta_min_minutes}–{rest.eta_max_minutes} min
                      </span>
                      <span>From {formatInrFromPaise(rest.min_matching_price_paise)}</span>
                      {!rest.is_open && (
                        <span className="font-semibold text-[var(--danger)]">Closed</span>
                      )}
                    </div>

                    {rest.top_matching_dishes.length > 0 && (
                      <ul className="mt-3 space-y-1.5 border-t border-[var(--border)] pt-3">
                        {rest.top_matching_dishes.slice(0, 2).map((d) => (
                          <li
                            key={d.id}
                            className="flex items-center justify-between gap-2 text-xs"
                          >
                            <span className="truncate text-[var(--ink)]">{d.name}</span>
                            <div className="flex shrink-0 items-center gap-2">
                              <span className="tabular-nums text-[var(--ink-secondary)]">
                                {formatInrFromPaise(d.price_paise)}
                              </span>
                              {rest.is_open && (
                                <button
                                  type="button"
                                  disabled={mutating}
                                  onClick={() => void handleQuickAdd(d.id)}
                                  className="rounded border border-[var(--border-strong)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink)] hover:border-[var(--accent)] hover:text-[var(--accent)]"
                                >
                                  {addedDishId === d.id ? "Added" : "+ Add"}
                                </button>
                              )}
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}

                    <Link
                      href={`/restaurants/${encodeURIComponent(rest.id)}`}
                      className="mt-auto pt-4 text-xs font-medium text-[var(--accent)] underline underline-offset-2"
                    >
                      View full menu ({rest.matching_dish_count} eligible)
                    </Link>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
