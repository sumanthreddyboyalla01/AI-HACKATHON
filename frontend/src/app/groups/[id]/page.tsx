"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  Check,
  Copy,
  Link2Off,
  Lock,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Unlock,
  UserMinus,
  Users,
} from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { apiFetch } from "@/lib/client-api";
import { formatAllergenLabel, formatDietLabel, formatInrFromPaise } from "@/lib/format";
import type {
  GetMenuResponse,
  GroupSessionView,
  PublicPreviewOrder,
  SearchRestaurantsResponse,
} from "@/lib/types";

export default function GroupDetailPage() {
  const params = useParams<{ id: string }>();
  const groupId = params.id;
  const router = useRouter();
  const { profile, loading } = useAuth();

  const [group, setGroup] = useState<GroupSessionView | null>(null);
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [eventsLog, setEventsLog] = useState<Array<{ id: number; message: string }>>([]);

  // Catalog picker for adding safe dishes
  const [restaurants, setRestaurants] = useState<SearchRestaurantsResponse["restaurants"]>([]);
  const [selectedRestId, setSelectedRestId] = useState<string>("");
  const [menu, setMenu] = useState<GetMenuResponse | null>(null);
  const [busy, setBusy] = useState(false);

  // Host budget & preview state
  const [budgetDraft, setBudgetDraft] = useState("");
  const [preview, setPreview] = useState<PublicPreviewOrder | null>(null);
  const lastEventIdRef = useRef<number>(0);

  const loadGroup = useCallback(async () => {
    try {
      const data = await apiFetch<GroupSessionView>(`/api/bff/groups/${encodeURIComponent(groupId)}`);
      setGroup(data);
      if (data.restaurant?.id) setSelectedRestId(data.restaurant.id);
      if (data.budget_paise != null) setBudgetDraft(String(Math.floor(data.budget_paise / 100)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load group session.");
    }
  }, [groupId]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const oneTime = sessionStorage.getItem(`tg_invite_${groupId}`);
      if (oneTime) {
        setInviteToken(oneTime);
        sessionStorage.removeItem(`tg_invite_${groupId}`);
      }
    }
  }, [groupId]);

  useEffect(() => {
    if (!loading && profile) void loadGroup();
  }, [loading, profile, loadGroup]);

  // Load open restaurants when group has no restaurant locked yet
  useEffect(() => {
    if (!profile || !group || group.restaurant) return;
    apiFetch<SearchRestaurantsResponse>(
      `/api/bff/restaurants?city=${encodeURIComponent(group.city)}&open_only=true&limit=20`,
    )
      .then((res) => {
        setRestaurants(res.restaurants);
        if (res.restaurants.length > 0 && !selectedRestId) {
          setSelectedRestId(res.restaurants[0].id);
        }
      })
      .catch(() => {});
  }, [profile, group, selectedRestId]);

  useEffect(() => {
    const rid = group?.restaurant?.id || selectedRestId;
    if (!profile || !rid) return;
    apiFetch<GetMenuResponse>(`/api/bff/restaurants/${encodeURIComponent(rid)}/menu`)
      .then((m) => setMenu(m))
      .catch(() => {});
  }, [profile, group?.restaurant?.id, selectedRestId]);

  // Live SSE updates with Last-Event-ID
  useEffect(() => {
    if (!profile || !groupId) return;
    let closed = false;
    const ctrl = new AbortController();

    const connect = async () => {
      try {
        const qs = lastEventIdRef.current
          ? `?last_event_id=${lastEventIdRef.current}`
          : "";
        const res = await fetch(`/api/bff/groups/${encodeURIComponent(groupId)}/events${qs}`, {
          signal: ctrl.signal,
          cache: "no-store",
        });
        if (!res.ok || !res.body) return;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (!closed) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() ?? "";
          for (const frame of frames) {
            if (!frame.trim() || frame.startsWith(":")) continue;
            let dataLine = "";
            for (const line of frame.split("\n")) {
              if (line.startsWith("data:")) dataLine += line.slice(5).trim();
            }
            if (!dataLine) continue;
            try {
              const evt = JSON.parse(dataLine) as {
                event_id: number;
                message: string;
                version: number;
              };
              if (evt.event_id > lastEventIdRef.current) {
                lastEventIdRef.current = evt.event_id;
                setEventsLog((prev) => [{ id: evt.event_id, message: evt.message }, ...prev].slice(0, 8));
                void loadGroup();
              }
            } catch {
              // ignore malformed heartbeat
            }
          }
        }
      } catch {
        // disconnected cleanly on unmount
      }
    };
    void connect();
    return () => {
      closed = true;
      ctrl.abort();
    };
  }, [profile, groupId, loadGroup]);

  const isHost = group?.viewer_role === "host";
  const shareUrl =
    inviteToken && typeof window !== "undefined"
      ? `${window.location.origin}/groups/join/${encodeURIComponent(inviteToken)}`
      : null;

  const addItem = async (dishId: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const existing = group?.items.find((i) => i.is_mine && i.dish_id === dishId);
      const nextQty = existing ? existing.quantity + 1 : 1;
      const updated = await apiFetch<GroupSessionView>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/items`,
        {
          method: "POST",
          body: JSON.stringify({ dish_id: dishId, quantity: nextQty }),
        },
      );
      setGroup(updated);
      setPreview(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Dish blocked by group safety or budget rules.");
    } finally {
      setBusy(false);
    }
  };

  const removeItem = async (itemId: string) => {
    setBusy(true);
    setError(null);
    try {
      const updated = await apiFetch<GroupSessionView>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}`,
        { method: "DELETE" },
      );
      setGroup(updated);
      setPreview(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove contribution.");
    } finally {
      setBusy(false);
    }
  };

  const rotateInvite = async () => {
    setError(null);
    try {
      const res = await apiFetch<{ invite_token: string }>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/invite/rotate`,
        { method: "POST" },
      );
      setInviteToken(res.invite_token);
      setNotice("New invitation link generated. Share it with your group.");
      await loadGroup();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rotate invite link.");
    }
  };

  const revokeInvite = async () => {
    setError(null);
    try {
      const updated = await apiFetch<GroupSessionView>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/invite/revoke`,
        { method: "POST" },
      );
      setGroup(updated);
      setInviteToken(null);
      setNotice("Invitation link revoked.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not revoke invite link.");
    }
  };

  const toggleLock = async () => {
    if (!group) return;
    setError(null);
    const next = group.status === "open" ? "locked" : "open";
    try {
      const updated = await apiFetch<GroupSessionView>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/status`,
        { method: "PATCH", body: JSON.stringify({ status: next }) },
      );
      setGroup(updated);
      setPreview(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update status.");
    }
  };

  const saveBudget = async () => {
    setError(null);
    const val = budgetDraft.trim() ? Number(budgetDraft) : null;
    if (val !== null && (!Number.isInteger(val) || val <= 0)) {
      setError("Budget must be a positive whole rupee amount.");
      return;
    }
    try {
      const updated = await apiFetch<GroupSessionView>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/budget`,
        { method: "PATCH", body: JSON.stringify({ budget_inr: val }) },
      );
      setGroup(updated);
      setPreview(null);
      setNotice("Group budget updated. Any previous preview was invalidated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update budget.");
    }
  };

  const removeParticipant = async (pid: string) => {
    setError(null);
    try {
      const updated = await apiFetch<GroupSessionView>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/participants/${encodeURIComponent(pid)}`,
        { method: "DELETE" },
      );
      setGroup(updated);
      setPreview(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove participant.");
    }
  };

  const createPreview = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch<PublicPreviewOrder>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/preview`,
        { method: "POST", body: "{}" },
      );
      setPreview(res);
      await loadGroup();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate group preview.");
    } finally {
      setBusy(false);
    }
  };

  const placeOrder = async () => {
    setBusy(true);
    setError(null);
    try {
      const order = await apiFetch<{ order_id: string; order_number: string }>(
        `/api/bff/groups/${encodeURIComponent(groupId)}/place-order`,
        { method: "POST", body: "{}" },
      );
      router.push(`/orders/${encodeURIComponent(order.order_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not place group order.");
    } finally {
      setBusy(false);
    }
  };

  if (!loading && !profile) {
    return (
      <div className="mx-auto max-w-xl px-4 py-16 text-center">
        <p className="text-sm text-[var(--ink-secondary)]">Sign in to access this group order.</p>
        <Link
          href={`/login?next=/groups/${encodeURIComponent(groupId)}`}
          className="mt-4 inline-flex rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white"
        >
          Sign in
        </Link>
      </div>
    );
  }

  if (!group) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-12 text-sm text-[var(--ink-secondary)]">
        {error ? (
          <div role="alert" className="rounded-md bg-[var(--danger-soft)] p-4 text-[var(--danger)]">
            {error}
          </div>
        ) : (
          "Loading group order..."
        )}
      </div>
    );
  }

  const pct =
    group.budget_paise && group.budget_paise > 0
      ? Math.min(100, Math.round((group.total_paise / group.budget_paise) * 100))
      : 0;

  return (
    <div className="mx-auto max-w-[1440px] px-4 py-8 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border)] pb-6">
        <div>
          <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
            Group Order · v{group.version} · {group.status.replace("_", " ")}
          </p>
          <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)]">{group.title}</h1>
          <p className="mt-1 text-sm text-[var(--ink-secondary)]">
            {group.restaurant ? `${group.restaurant.name} · ` : ""}
            {group.city} · Your role: <span className="capitalize font-medium">{group.viewer_role}</span>
          </p>
        </div>

        {isHost && group.status !== "checked_out" && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void toggleLock()}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-2 text-xs font-medium hover:border-[var(--accent)]"
            >
              {group.status === "open" ? (
                <>
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Lock cart
                </>
              ) : (
                <>
                  <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                  Reopen cart
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => void rotateInvite()}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-2 text-xs font-medium hover:border-[var(--accent)]"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              New invite link
            </button>
            {group.invite_active && (
              <button
                type="button"
                onClick={() => void revokeInvite()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[var(--danger)]/40 bg-[var(--surface)] px-3 py-2 text-xs font-medium text-[var(--danger)]"
              >
                <Link2Off className="h-3.5 w-3.5" aria-hidden="true" />
                Revoke invite
              </button>
            )}
          </div>
        )}
      </div>

      {notice && (
        <div
          role="status"
          className="mt-4 rounded-md border border-[var(--safe)]/30 bg-[var(--safe-soft)] px-4 py-2.5 text-sm text-[var(--safe)]"
        >
          {notice}
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="mt-4 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-2.5 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      {shareUrl && isHost && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-[var(--accent)]/30 bg-[var(--accent-soft)] px-4 py-3 text-xs">
          <div className="min-w-0 flex-1">
            <p className="font-semibold text-[var(--ink)]">
              Shareable invite link (shown once — stored hashed on server)
            </p>
            <p className="mt-0.5 truncate font-mono text-[var(--ink-secondary)]">{shareUrl}</p>
          </div>
          <button
            type="button"
            onClick={() => {
              void navigator.clipboard?.writeText(shareUrl);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            }}
            className="inline-flex items-center gap-1.5 rounded-md bg-[var(--ink)] px-3 py-1.5 font-medium text-white"
          >
            {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? "Copied" : "Copy link"}
          </button>
        </div>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_380px]">
        {/* Menu Selection */}
        <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-display text-xl font-medium text-[var(--ink)]">Add safe dishes</h2>
            {!group.restaurant && restaurants.length > 0 && (
              <select
                aria-label="Choose restaurant"
                value={selectedRestId}
                onChange={(e) => setSelectedRestId(e.target.value)}
                className="rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 text-xs"
              >
                {restaurants.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} ({r.cuisine})
                  </option>
                ))}
              </select>
            )}
          </div>
          <p className="mt-1 flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--safe)]" aria-hidden="true" />
            Server enforces combined host + participant dietary and allergen rules on every item.
          </p>

          {group.status !== "open" ? (
            <p className="mt-4 rounded-md bg-[var(--surface-muted)] px-4 py-3 text-sm text-[var(--ink-secondary)]">
              This group order is currently <strong>{group.status.replace("_", " ")}</strong>.
              {group.last_order_id && isHost && (
                <>
                  {" "}
                  <Link
                    href={`/orders/${encodeURIComponent(group.last_order_id)}`}
                    className="font-medium text-[var(--accent)] underline"
                  >
                    Track order
                  </Link>
                </>
              )}
            </p>
          ) : (
            <div className="mt-4 divide-y divide-[var(--border)]">
              {menu?.dishes
                .slice(0, 20)
                .map((d) => {
                  const blocked = !d.orderable;
                  return (
                    <div
                      key={d.id}
                      className={`flex items-center justify-between gap-3 py-3 text-sm ${
                        blocked ? "opacity-60" : ""
                      }`}
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-[var(--ink)]">{d.name}</p>
                        <p className="text-xs text-[var(--ink-muted)]">
                          {d.veg_type}
                          {d.jain_friendly ? " · Jain" : ""} · Spice {d.spice_level}/5 ·{" "}
                          {formatInrFromPaise(d.price_paise)}
                          {blocked ? " · Restricted by safety policy" : ""}
                        </p>
                      </div>
                      <button
                        type="button"
                        disabled={busy || blocked}
                        title={
                          blocked
                            ? "Excluded by your dietary or allergen safety policy"
                            : `Add ${d.name}`
                        }
                        onClick={() => void addItem(d.id)}
                        className="shrink-0 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium hover:border-[var(--accent)] hover:text-[var(--accent)] disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        {blocked ? "Blocked" : "Add"}
                      </button>
                    </div>
                  );
                })}
            </div>
          )}
        </section>

        {/* Live Group Cart & Participants */}
        <aside className="space-y-5">
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
            <h2 className="flex items-center gap-2 font-display text-xl font-medium">
              <Users className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              Participants ({group.participants.length})
            </h2>
            <ul className="mt-3 space-y-2 text-xs">
              {group.participants.map((p) => (
                <li
                  key={p.id}
                  className="flex items-center justify-between gap-2 rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2"
                >
                  <div>
                    <p className="font-medium text-[var(--ink)]">
                      {p.display_name}
                      {p.is_me ? " (you)" : ""} ·{" "}
                      <span className="capitalize text-[var(--ink-muted)]">{p.role}</span>
                    </p>
                    <p className="text-[11px] text-[var(--ink-muted)]">
                      {formatDietLabel(p.diet)}
                      {p.allergens.length > 0
                        ? ` · No ${p.allergens.map(formatAllergenLabel).join(", ")}`
                        : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-medium">
                      {formatInrFromPaise(p.contribution_paise)}
                    </span>
                    {isHost && p.role !== "host" && group.status !== "checked_out" && (
                      <button
                        type="button"
                        aria-label={`Remove ${p.display_name}`}
                        onClick={() => void removeParticipant(p.id)}
                        className="text-[var(--ink-muted)] hover:text-[var(--danger)]"
                      >
                        <UserMinus className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
            <h2 className="font-display text-xl font-medium">Shared cart</h2>
            <div className="mt-2 flex items-baseline justify-between text-sm">
              <span className="text-[var(--ink-secondary)]">Total</span>
              <span className="font-mono text-base font-semibold text-[var(--ink)]">
                {formatInrFromPaise(group.total_paise)}
              </span>
            </div>
            {group.budget_paise != null && (
              <div className="mt-2">
                <div className="flex justify-between text-[11px] text-[var(--ink-muted)]">
                  <span>Host budget</span>
                  <span>{formatInrFromPaise(group.budget_paise)}</span>
                </div>
                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-[var(--surface-muted)]">
                  <div
                    className={`h-full ${group.exceeds_budget ? "bg-[var(--danger)]" : "bg-[var(--accent)]"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            )}

            {isHost && group.status === "open" && (
              <div className="mt-3 flex gap-2">
                <input
                  type="number"
                  min={1}
                  aria-label="Update group budget in rupees"
                  placeholder="Budget (₹)"
                  value={budgetDraft}
                  onChange={(e) => setBudgetDraft(e.target.value)}
                  className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-2.5 py-1.5 text-xs"
                />
                <button
                  type="button"
                  onClick={() => void saveBudget()}
                  className="shrink-0 rounded-md border border-[var(--border-strong)] px-3 py-1.5 text-xs font-medium"
                >
                  Save
                </button>
              </div>
            )}

            <ul className="mt-4 divide-y divide-[var(--border)] text-xs">
              {group.items.length === 0 ? (
                <li className="py-3 text-[var(--ink-muted)]">No contributions yet.</li>
              ) : (
                group.items.map((it) => (
                  <li key={it.id} className="flex items-center justify-between gap-2 py-2.5">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-[var(--ink)]">
                        {it.dish_name} × {it.quantity}
                      </p>
                      <p className="text-[11px] text-[var(--ink-muted)]">
                        Added by {it.participant_name}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono">{formatInrFromPaise(it.line_total_paise)}</span>
                      {(it.is_mine || isHost) && group.status !== "checked_out" && (
                        <button
                          type="button"
                          aria-label={`Remove ${it.dish_name}`}
                          onClick={() => void removeItem(it.id)}
                          className="text-[var(--ink-muted)] hover:text-[var(--danger)]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </li>
                ))
              )}
            </ul>

            {isHost && group.items.length > 0 && group.status !== "checked_out" && (
              <div className="mt-4 space-y-2 border-t border-[var(--border)] pt-4">
                {!preview ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void createPreview()}
                    className="w-full rounded-md bg-[var(--ink)] px-4 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent)] disabled:opacity-50"
                  >
                    Lock &amp; preview checkout
                  </button>
                ) : (
                  <div className="space-y-2 rounded-md border border-[var(--accent)]/40 bg-[var(--accent-soft)] p-3 text-xs">
                    <p className="font-semibold text-[var(--ink)]">Host approval required</p>
                    <p>
                      Final total: <strong>{formatInrFromPaise(preview.total_paise)}</strong> · ETA{" "}
                      {preview.eta_minutes} min
                    </p>
                    <p className="text-[11px] text-[var(--ink-muted)]">
                      {preview.simulated_pricing_note}
                    </p>
                    {preview.requires_big_order_ack && !preview.big_order_acked && (
                      <p className="text-[var(--warn)]">
                        Order exceeds ₹2,000 — complete high-value acknowledgement on Checkout before placing.
                      </p>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void placeOrder()}
                      className="w-full rounded-md bg-[var(--accent)] px-4 py-2 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-50"
                    >
                      Confirm &amp; place group order
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          {eventsLog.length > 0 && (
            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
              <p className="font-mono text-[10px] uppercase tracking-wider text-[var(--ink-muted)]">
                Live activity
              </p>
              <ul className="mt-2 space-y-1 text-xs text-[var(--ink-secondary)]">
                {eventsLog.map((e) => (
                  <li key={e.id}>{e.message}</li>
                ))}
              </ul>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
