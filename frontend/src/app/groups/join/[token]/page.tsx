"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import { apiFetch } from "@/lib/client-api";
import { formatAllergenLabel, formatDietLabel } from "@/lib/format";
import { COMMON_ALLERGENS, type DietType, type GroupSessionView } from "@/lib/types";

const DIETS: DietType[] = ["veg", "jain", "eggetarian", "nonveg"];

export default function JoinGroupPage() {
  const params = useParams<{ token: string }>();
  const token = params.token;
  const router = useRouter();
  const { profile, loading } = useAuth();

  const [displayName, setDisplayName] = useState(profile?.full_name ?? "");
  const [diet, setDiet] = useState<DietType>(profile?.diet ?? "veg");
  const [allergens, setAllergens] = useState<string[]>(profile?.allergens ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleJoin = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const joined = await apiFetch<GroupSessionView>("/api/bff/groups/join", {
        method: "POST",
        body: JSON.stringify({
          invite_token: token,
          display_name: displayName.trim() || profile?.full_name || "Guest",
          diet,
          allergens,
        }),
      });
      router.push(`/groups/${encodeURIComponent(joined.id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not join group order.");
    } finally {
      setBusy(false);
    }
  };

  if (!loading && !profile) {
    return (
      <div className="mx-auto max-w-md px-4 py-16 text-center">
        <h1 className="font-display text-3xl">Join group order</h1>
        <p className="mt-2 text-sm text-[var(--ink-secondary)]">
          Sign in or create an account to join this invitation securely.
        </p>
        <div className="mt-5 flex justify-center gap-3">
          <Link
            href={`/login?next=/groups/join/${encodeURIComponent(token)}`}
            className="rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white"
          >
            Sign in
          </Link>
          <Link
            href={`/signup?next=/groups/join/${encodeURIComponent(token)}`}
            className="rounded-md border border-[var(--border-strong)] px-5 py-2.5 text-sm font-medium"
          >
            Create account
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-lg px-4 py-12">
      <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
        Invitation
      </p>
      <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)]">
        Join group order
      </h1>
      <p className="mt-2 text-sm text-[var(--ink-secondary)]">
        Your dietary and allergen selections are enforced alongside the host&apos;s restrictions.
        You will never see the host&apos;s private address or unrelated orders.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-3 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      <form
        onSubmit={handleJoin}
        className="mt-6 space-y-5 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6"
      >
        <div>
          <label htmlFor="join-name" className="block text-sm font-medium">
            Display name
          </label>
          <input
            id="join-name"
            type="text"
            required
            maxLength={80}
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder={profile?.full_name ?? "Your name"}
            className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 text-sm"
          />
        </div>

        <fieldset>
          <legend className="text-sm font-medium">Dietary preference</legend>
          <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {DIETS.map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={diet === d}
                onClick={() => setDiet(d)}
                className={`rounded-md border px-3 py-2 text-xs font-medium ${
                  diet === d
                    ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                    : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink-secondary)]"
                }`}
              >
                {formatDietLabel(d)}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset>
          <legend className="text-sm font-medium">Allergens</legend>
          <div className="mt-2 flex flex-wrap gap-2">
            {COMMON_ALLERGENS.map((a) => {
              const active = allergens.includes(a);
              return (
                <button
                  key={a}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setAllergens((prev) =>
                      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a],
                    )
                  }
                  className={`rounded-md border px-2.5 py-1 text-xs font-medium ${
                    active
                      ? "border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger)]"
                      : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink-secondary)]"
                  }`}
                >
                  {formatAllergenLabel(a)}
                </button>
              );
            })}
          </div>
        </fieldset>

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent)] disabled:opacity-50"
        >
          {busy ? "Joining..." : "Join group session"}
        </button>
      </form>
    </div>
  );
}
