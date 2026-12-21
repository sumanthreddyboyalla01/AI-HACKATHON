"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Cloud, CloudRain, Clock, Sun, Thermometer } from "lucide-react";
import { apiFetch } from "@/lib/client-api";
import { formatInrFromPaise } from "@/lib/format";
import type { ContextualRecommendationsResponse } from "@/lib/types";

interface ContextCardProps {
  compact?: boolean;
  onQuickPrompt?: (prompt: string) => void;
}

function WeatherIcon({ category }: { category?: string }) {
  if (category === "rainy") {
    return <CloudRain className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />;
  }
  if (category === "clear") {
    return <Sun className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />;
  }
  if (category === "cool") {
    return <Thermometer className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />;
  }
  return <Cloud className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />;
}

export function ContextCard({ compact = false, onQuickPrompt }: ContextCardProps) {
  const [data, setData] = useState<ContextualRecommendationsResponse | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch<ContextualRecommendationsResponse>("/api/bff/context/recommendations")
      .then((res) => {
        if (active) setData(res);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, []);

  if (failed || !data) return null;

  const { weather, meal_context: meal, recommendations } = data;

  return (
    <section
      aria-label="Live weather and meal context"
      className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-3 text-[var(--ink-secondary)]">
          <span className="inline-flex items-center gap-1.5 font-medium text-[var(--ink)]">
            <Clock className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
            {meal.label} · {data.city}
          </span>
          {weather.available ? (
            <span className="inline-flex items-center gap-1.5">
              <WeatherIcon category={weather.category} />
              <span>
                {weather.temperature_c != null ? `${Math.round(weather.temperature_c)}°C` : ""}
                {weather.condition ? ` · ${weather.condition}` : ""}
              </span>
              {weather.observed_at && (
                <span className="font-mono text-[10px] text-[var(--ink-muted)]">
                  (Open-Meteo)
                </span>
              )}
            </span>
          ) : (
            <span className="text-[var(--ink-muted)]">
              Live weather unavailable — showing time-aware picks only.
            </span>
          )}
        </div>
        <span className="text-[11px] text-[var(--ink-muted)]">
          {weather.available && weather.recommendation_reason
            ? weather.recommendation_reason
            : meal.suggestion_hint}
        </span>
      </div>

      {!compact && recommendations.length > 0 && (
        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {recommendations.slice(0, 3).map((rec) => (
            <Link
              key={`${rec.restaurant_id}-${rec.dish_id}`}
              href={`/restaurants/${encodeURIComponent(rec.restaurant_id)}`}
              className="flex items-center justify-between gap-2 rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-xs transition-colors hover:border-[var(--accent)]"
            >
              <div className="min-w-0">
                <p className="truncate font-medium text-[var(--ink)]">{rec.dish_name}</p>
                <p className="truncate text-[11px] text-[var(--ink-muted)]">
                  {rec.restaurant_name} ·{" "}
                  {rec.eta_min_minutes != null && rec.eta_max_minutes != null
                    ? `${rec.eta_min_minutes}–${rec.eta_max_minutes} min`
                    : "ETA on menu"}
                </p>
              </div>
              <span className="shrink-0 font-mono font-medium text-[var(--ink)]">
                {formatInrFromPaise(rec.price_paise)}
              </span>
            </Link>
          ))}
        </div>
      )}

      {compact && onQuickPrompt && recommendations.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {recommendations.slice(0, 2).map((rec) => (
            <button
              key={rec.dish_id}
              type="button"
              onClick={() =>
                onQuickPrompt(
                  `Tell me about ${rec.dish_name} from ${rec.restaurant_name} and whether it fits my profile.`,
                )
              }
              className="rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-[11px] text-[var(--ink-secondary)] hover:border-[var(--accent)] hover:text-[var(--ink)]"
            >
              {rec.dish_name} · {formatInrFromPaise(rec.price_paise)}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
