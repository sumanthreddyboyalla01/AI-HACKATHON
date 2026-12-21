"use client";

import React, { useCallback, useEffect, useState } from "react";
import { MapPin, Plus, Save, Trash2 } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { useCart } from "@/components/CartProvider";
import { apiFetch } from "@/lib/client-api";
import { formatAllergenLabel, formatDietLabel, formatInrFromPaise } from "@/lib/format";
import {
  COMMON_ALLERGENS,
  SUPPORTED_CITIES,
  type DerivedPreferences,
  type DietType,
  type UserAddress,
  type UserProfile,
} from "@/lib/types";

const DIETS: DietType[] = ["veg", "jain", "eggetarian", "nonveg"];

export default function ProfilePage() {
  const { profile, setProfile } = useAuth();
  const { refreshCart } = useCart();

  const [fullName, setFullName] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [addresses, setAddresses] = useState<UserAddress[]>([]);
  const [prefs, setPrefs] = useState<DerivedPreferences | null>(null);
  const [tzValue, setTzValue] = useState("Asia/Kolkata");
  const [persEnabled, setPersEnabled] = useState(true);
  const [persBusy, setPersBusy] = useState(false);

  // Add address form
  const [addrLabel, setAddrLabel] = useState("Home");
  const [addrLine, setAddrLine] = useState("");
  const [addrCity, setAddrCity] = useState("Bengaluru");
  const [addrLat, setAddrLat] = useState("12.9716");
  const [addrLng, setAddrLng] = useState("77.5946");
  const [addrBusy, setAddrBusy] = useState(false);

  useEffect(() => {
    if (!profile) return;
    setFullName(profile.full_name);
    setDiet(profile.diet);
    setAllergens(profile.allergens);
    setCity(profile.city);
    setBudget(profile.budget_inr != null ? String(profile.budget_inr) : "");
    setAddrCity(profile.city);
    if (profile.timezone) setTzValue(profile.timezone);
    if (typeof profile.personalization_enabled === "boolean") {
      setPersEnabled(profile.personalization_enabled);
    }
  }, [profile]);

  const loadAux = useCallback(async () => {
    const [addrs, p] = await Promise.all([
      apiFetch<UserAddress[]>("/api/bff/me/addresses").catch(() => []),
      apiFetch<DerivedPreferences>("/api/bff/me/preferences/derived").catch(() => null),
    ]);
    setAddresses(addrs);
    setPrefs(p);
  }, []);

  useEffect(() => {
    if (profile) void loadAux();
  }, [profile, loadAux]);

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSavedMsg(null);
    setError(null);
    const parsedBudget = budget.trim() ? Number(budget) : null;
    if (parsedBudget !== null && (!Number.isInteger(parsedBudget) || parsedBudget <= 0)) {
      setError("Budget must be a positive whole rupee amount.");
      setSaving(false);
      return;
    }
    try {
      const updated = await apiFetch<UserProfile>("/api/bff/me/profile", {
        method: "PUT",
        body: JSON.stringify({
          full_name: fullName.trim(),
          diet,
          allergens,
          city,
          budget: parsedBudget,
        }),
      });
      setProfile(updated);
      await refreshCart();
      setSavedMsg("Profile saved. Any open checkout previews were invalidated for safety.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update profile.");
    } finally {
      setSaving(false);
    }
  };

  const addAddress = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!addrLine.trim()) return;
    setAddrBusy(true);
    setError(null);
    try {
      await apiFetch<UserAddress>("/api/bff/me/addresses", {
        method: "POST",
        body: JSON.stringify({
          label: addrLabel.trim() || "Saved",
          address_line: addrLine.trim(),
          city: addrCity,
          lat: Number(addrLat),
          lng: Number(addrLng),
          is_default: addresses.length === 0,
        }),
      });
      setAddrLine("");
      await loadAux();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save address.");
    } finally {
      setAddrBusy(false);
    }
  };

  const removeAddress = async (id: string) => {
    try {
      await apiFetch(`/api/bff/me/addresses/${encodeURIComponent(id)}`, {
        method: "DELETE",
      });
      await loadAux();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete address.");
    }
  };

  return (
    <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6 lg:py-12">
      <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
        Personalization &amp; Safety
      </p>
      <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
        Profile &amp; restrictions
      </h1>
      <p className="mt-2 text-sm text-[var(--ink-secondary)]">
        Changes take effect immediately across search, menus, Genie chat, and MCP tools, and
        invalidate any active checkout confirmation.
      </p>

      {savedMsg && (
        <div
          role="status"
          className="mt-5 rounded-md border border-[var(--safe)]/30 bg-[var(--safe-soft)] px-4 py-3 text-sm text-[var(--safe)]"
        >
          {savedMsg}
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

      <form
        onSubmit={saveProfile}
        className="mt-6 space-y-5 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="prof-name" className="block text-sm font-medium">
              Full name
            </label>
            <input
              id="prof-name"
              type="text"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 text-sm"
            />
          </div>

          <div>
            <label htmlFor="prof-city" className="block text-sm font-medium">
              Default city
            </label>
            <select
              id="prof-city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 text-sm"
            >
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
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
                className={`rounded-md border px-3 py-2 text-sm font-medium ${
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
          <legend className="text-sm font-medium">Allergens excluded</legend>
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
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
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
          <p className="mt-2 text-[11px] text-[var(--ink-muted)]">
            Dataset allergen checks include supplementary ingredient metadata but cannot guarantee
            medical safety or prevent kitchen cross-contamination.
          </p>
        </fieldset>

        <div className="max-w-[200px]">
          <label htmlFor="prof-budget" className="block text-sm font-medium">
            Default budget (₹)
          </label>
          <input
            id="prof-budget"
            type="number"
            min={1}
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="No limit"
            className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 text-sm"
          />
        </div>

        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-2 rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent)] disabled:opacity-50"
        >
          <Save className="h-4 w-4" aria-hidden="true" />
          {saving ? "Saving..." : "Save profile"}
        </button>
      </form>

      {/* Delivery Addresses */}
      <section className="mt-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6">
        <h2 className="flex items-center gap-2 font-display text-xl font-medium">
          <MapPin className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          Delivery addresses
        </h2>

        <ul className="mt-4 divide-y divide-[var(--border)]">
          {addresses.map((a) => (
            <li key={a.id} className="flex items-start justify-between gap-3 py-3 text-sm">
              <div>
                <p className="font-medium text-[var(--ink)]">
                  {a.label}{" "}
                  {a.is_default && (
                    <span className="ml-1 text-[11px] font-medium text-[var(--safe)]">
                      (Default)
                    </span>
                  )}
                </p>
                <p className="text-xs text-[var(--ink-secondary)]">
                  {a.address_line}, {a.city} · ({a.lat.toFixed(4)}, {a.lng.toFixed(4)})
                </p>
              </div>
              {addresses.length > 1 && (
                <button
                  type="button"
                  aria-label={`Delete ${a.label}`}
                  onClick={() => void removeAddress(a.id)}
                  className="rounded p-1.5 text-[var(--ink-muted)] hover:bg-[var(--danger-soft)] hover:text-[var(--danger)]"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </li>
          ))}
        </ul>

        <form onSubmit={addAddress} className="mt-5 space-y-3 border-t border-[var(--border)] pt-4">
          <p className="text-xs font-semibold text-[var(--ink)]">Add new address</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Label (e.g. Office)"
              value={addrLabel}
              onChange={(e) => setAddrLabel(e.target.value)}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-sm"
            />
            <select
              value={addrCity}
              onChange={(e) => setAddrCity(e.target.value)}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-sm"
            >
              {SUPPORTED_CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <input
            type="text"
            placeholder="Street address"
            required
            value={addrLine}
            onChange={(e) => setAddrLine(e.target.value)}
            className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-sm"
          />
          <div className="grid gap-3 sm:grid-cols-3">
            <input
              type="number"
              step="0.0001"
              aria-label="Latitude"
              value={addrLat}
              onChange={(e) => setAddrLat(e.target.value)}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-xs font-mono"
            />
            <input
              type="number"
              step="0.0001"
              aria-label="Longitude"
              value={addrLng}
              onChange={(e) => setAddrLng(e.target.value)}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-xs font-mono"
            />
            <button
              type="submit"
              disabled={addrBusy}
              className="inline-flex items-center justify-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-2 text-xs font-medium hover:border-[var(--accent)]"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Add address
            </button>
          </div>
        </form>
      </section>

      {/* Real Order-Derived Preference Memory & Controls */}
      <section className="mt-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-display text-xl font-medium">Personalization &amp; order memory</h2>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Timezone"
              value={tzValue}
              onChange={(e) => setTzValue(e.target.value)}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-2.5 py-1.5 text-xs"
            >
              <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
              <option value="UTC">UTC</option>
              <option value="Asia/Dubai">Asia/Dubai</option>
              <option value="Europe/London">Europe/London</option>
              <option value="America/New_York">America/New_York</option>
            </select>
            <button
              type="button"
              disabled={persBusy}
              onClick={async () => {
                setPersBusy(true);
                setError(null);
                try {
                  const next = !persEnabled;
                  const res = await apiFetch<{
                    personalization_enabled: boolean;
                    timezone: string;
                  }>("/api/bff/me/personalization", {
                    method: "PUT",
                    body: JSON.stringify({
                      personalization_enabled: next,
                      timezone: tzValue,
                    }),
                  });
                  setPersEnabled(res.personalization_enabled);
                  setTzValue(res.timezone);
                  await loadAux();
                  setSavedMsg(
                    res.personalization_enabled
                      ? "Personalization enabled."
                      : "Personalization disabled. Derived suggestions are now hidden.",
                  );
                } catch (err) {
                  setError(
                    err instanceof Error ? err.message : "Could not update personalization.",
                  );
                } finally {
                  setPersBusy(false);
                }
              }}
              className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
                persEnabled
                  ? "border-[var(--safe)]/40 bg-[var(--safe-soft)] text-[var(--safe)]"
                  : "border-[var(--border-strong)] bg-[var(--bg)] text-[var(--ink-secondary)]"
              }`}
            >
              Memory: {persEnabled ? "Enabled" : "Off"}
            </button>
            <button
              type="button"
              disabled={persBusy}
              onClick={async () => {
                setPersBusy(true);
                setError(null);
                try {
                  const res = await apiFetch<{
                    cleared_conversations: number;
                    personalization_enabled: boolean;
                  }>("/api/bff/me/personalization/history", { method: "DELETE" });
                  setPersEnabled(res.personalization_enabled);
                  await loadAux();
                  setSavedMsg(
                    `Cleared ${res.cleared_conversations} conversation(s) and paused preference memory.`,
                  );
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Could not clear history.");
                } finally {
                  setPersBusy(false);
                }
              }}
              className="rounded-md border border-[var(--danger)]/40 px-3 py-1.5 text-xs font-medium text-[var(--danger)] hover:bg-[var(--danger-soft)]"
            >
              Clear memory
            </button>
          </div>
        </div>
        {!prefs || !persEnabled ? (
          <p className="mt-3 text-sm text-[var(--ink-secondary)]">
            Preference memory is paused. Turn it back on to see order-derived suggestions (orders
            themselves stay safely in your order history).
          </p>
        ) : prefs.order_count === 0 ? (
          <p className="mt-3 text-sm text-[var(--ink-secondary)]">
            No completed orders yet. Preference memory is derived strictly from your authorized
            order history — never invented.
          </p>
        ) : (
          <div className="mt-3 space-y-2 text-sm text-[var(--ink-secondary)]">
            <p>
              Authorized orders: <strong className="text-[var(--ink)]">{prefs.order_count}</strong>
              {prefs.avg_order_paise != null && (
                <> · Avg {formatInrFromPaise(prefs.avg_order_paise)}</>
              )}
              {prefs.min_order_paise != null && prefs.max_order_paise != null && (
                <>
                  {" "}
                  · Range {formatInrFromPaise(prefs.min_order_paise)}–
                  {formatInrFromPaise(prefs.max_order_paise)}
                </>
              )}
              {prefs.preferred_spice_level != null && (
                <> · Typical spice {prefs.preferred_spice_level}/5</>
              )}
            </p>
            {prefs.preferred_cuisines && prefs.preferred_cuisines.length > 0 && (
              <p>
                Preferred cuisines:{" "}
                {prefs.preferred_cuisines
                  .map((c) => `${c.cuisine} (${c.order_count})`)
                  .join(", ")}
              </p>
            )}
            {prefs.top_dishes.length > 0 && (
              <p>
                Frequent dishes:{" "}
                {prefs.top_dishes.map((d) => `${d.name} (${d.count}×)`).join(", ")}
              </p>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
