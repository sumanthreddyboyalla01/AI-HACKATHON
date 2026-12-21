"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import { formatAllergenLabel, formatDietLabel } from "@/lib/format";
import {
  COMMON_ALLERGENS,
  SUPPORTED_CITIES,
  type DietType,
} from "@/lib/types";

const DIETS: DietType[] = ["veg", "jain", "eggetarian", "nonveg"];

export default function SignupPage() {
  const router = useRouter();
  const { signup } = useAuth();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState<string>("Bengaluru");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState<string>("500");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAllergen = (a: string) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]));
  };

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (fullName.trim().length < 2) {
      setError("Please enter your name.");
      return;
    }
    if (!email.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (password.length < 10) {
      setError("Password must be at least 10 characters.");
      return;
    }
    const parsedBudget = budget.trim() ? Number(budget) : null;
    if (parsedBudget !== null && (!Number.isInteger(parsedBudget) || parsedBudget <= 0)) {
      setError("Budget must be a positive whole rupee amount.");
      return;
    }

    setSubmitting(true);
    try {
      await signup({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        city,
        diet,
        allergens,
        budget: parsedBudget,
      });
      router.push("/chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create account.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-xl px-4 py-10 sm:py-14">
      <div className="animate-enter rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 sm:p-8">
        <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
          Personal safety profile
        </p>
        <h1 className="mt-2 font-display text-3xl font-normal text-[var(--ink)]">
          Create your account
        </h1>
        <p className="mt-2 text-sm text-[var(--ink-secondary)]">
          Your diet, allergens, and default budget are enforced automatically on every search,
          cart update, and MCP order.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-5 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-3.5 py-2.5 text-sm text-[var(--danger)]"
          >
            {error}
          </div>
        )}

        <form onSubmit={onSubmit} className="mt-6 space-y-5" noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="signup-name" className="block text-sm font-medium text-[var(--ink)]">
                Full name
              </label>
              <input
                id="signup-name"
                type="text"
                autoComplete="name"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Asha Rao"
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm text-[var(--ink)] focus:border-[var(--accent)]"
              />
            </div>

            <div>
              <label htmlFor="signup-city" className="block text-sm font-medium text-[var(--ink)]">
                City
              </label>
              <select
                id="signup-city"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm text-[var(--ink)] focus:border-[var(--accent)]"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="signup-email" className="block text-sm font-medium text-[var(--ink)]">
                Email
              </label>
              <input
                id="signup-email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="asha@example.com"
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm text-[var(--ink)] focus:border-[var(--accent)]"
              />
            </div>

            <div>
              <label htmlFor="signup-password" className="block text-sm font-medium text-[var(--ink)]">
                Password (min 10 chars)
              </label>
              <input
                id="signup-password"
                type="password"
                autoComplete="new-password"
                required
                minLength={10}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm text-[var(--ink)] focus:border-[var(--accent)]"
              />
            </div>
          </div>

          <fieldset>
            <legend className="text-sm font-medium text-[var(--ink)]">Dietary preference</legend>
            <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {DIETS.map((d) => (
                <button
                  key={d}
                  type="button"
                  aria-pressed={diet === d}
                  onClick={() => setDiet(d)}
                  className={`rounded-md border px-3 py-2 text-sm font-medium transition-colors ${
                    diet === d
                      ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                      : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink-secondary)] hover:border-[var(--border-strong)]"
                  }`}
                >
                  {formatDietLabel(d)}
                </button>
              ))}
            </div>
          </fieldset>

          <fieldset>
            <legend className="text-sm font-medium text-[var(--ink)]">
              Allergens to exclude
            </legend>
            <div className="mt-2 flex flex-wrap gap-2">
              {COMMON_ALLERGENS.map((a) => {
                const selected = allergens.includes(a);
                return (
                  <button
                    key={a}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleAllergen(a)}
                    className={`rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
                      selected
                        ? "border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger)]"
                        : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink-secondary)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    {formatAllergenLabel(a)}
                  </button>
                );
              })}
            </div>
            <p className="mt-2 text-[11px] text-[var(--ink-muted)]">
              Safety enforcement uses supplied catalog metadata plus supplementary checks; it cannot
              guarantee against kitchen cross-contamination.
            </p>
          </fieldset>

          <div className="max-w-[200px]">
            <label htmlFor="signup-budget" className="block text-sm font-medium text-[var(--ink)]">
              Default budget (₹)
            </label>
            <input
              id="signup-budget"
              type="number"
              min={1}
              step={1}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              placeholder="Optional"
              className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2.5 text-sm text-[var(--ink)] focus:border-[var(--accent)]"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-[var(--ink)] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent)] disabled:opacity-50"
          >
            {submitting ? "Creating account..." : "Create account & open Genie"}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-[var(--ink-secondary)]">
          Already registered?{" "}
          <Link href="/login" className="font-medium text-[var(--accent)] underline underline-offset-2">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
