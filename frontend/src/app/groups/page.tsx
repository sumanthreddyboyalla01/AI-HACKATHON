"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Plus, Users } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { apiFetch } from "@/lib/client-api";
import { formatInrFromPaise } from "@/lib/format";
import type { GroupSessionView } from "@/lib/types";

export default function GroupsPage() {
  const { profile, loading } = useAuth();
  const router = useRouter();
  const [groups, setGroups] = useState<GroupSessionView[]>([]);
  const [fetching, setFetching] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [budget, setBudget] = useState("");
  const [creating, setCreating] = useState(false);

  const [inviteInput, setInviteInput] = useState("");

  const loadGroups = useCallback(async () => {
    setFetching(true);
    try {
      const data = await apiFetch<GroupSessionView[]>("/api/bff/groups");
      setGroups(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load group orders.");
    } finally {
      setFetching(false);
    }
  }, []);

  useEffect(() => {
    if (!loading && profile) void loadGroups();
    if (!loading && !profile) setFetching(false);
  }, [loading, profile, loadGroups]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (title.trim().length < 2) {
      setError("Enter a group title of at least 2 characters.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : null;
      if (parsedBudget !== null && (!Number.isInteger(parsedBudget) || parsedBudget <= 0)) {
        setError("Group budget must be a positive whole rupee amount.");
        setCreating(false);
        return;
      }
      const created = await apiFetch<GroupSessionView>("/api/bff/groups", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          budget_inr: parsedBudget,
        }),
      });
      if (created.invite_token && typeof window !== "undefined") {
        // One-time handoff via sessionStorage strictly for immediate host copy on redirect
        sessionStorage.setItem(`tg_invite_${created.id}`, created.invite_token);
      }
      router.push(`/groups/${encodeURIComponent(created.id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create group order.");
    } finally {
      setCreating(false);
    }
  };

  const handleJoinRedirect = (e: React.FormEvent) => {
    e.preventDefault();
    const raw = inviteInput.trim();
    if (!raw) return;
    const parts = raw.split("/groups/join/");
    const token = (parts.length > 1 ? parts[1] : raw).split(/[?#]/)[0].trim();
    if (token) router.push(`/groups/join/${encodeURIComponent(token)}`);
  };

  if (!loading && !profile) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-16 text-center">
        <h1 className="font-display text-3xl text-[var(--ink)]">Group ordering</h1>
        <p className="mt-2 text-sm text-[var(--ink-secondary)]">
          Sign in to host or join a collaborative food order.
        </p>
        <Link
          href="/login?next=/groups"
          className="mt-5 inline-flex items-center rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent)]"
        >
          Sign in
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:py-12">
      <p className="font-mono text-xs uppercase tracking-[0.16em] text-[var(--accent)]">
        Collaborative Ordering
      </p>
      <h1 className="mt-1 font-display text-3xl font-normal text-[var(--ink)] sm:text-4xl">
        Group orders
      </h1>
      <p className="mt-2 max-w-2xl text-sm text-[var(--ink-secondary)]">
        Invite friends with an expiring link. Everyone picks dishes under combined dietary and
        allergen safety rules, while only the host controls the budget, delivery address, and final
        order approval.
      </p>

      {error && (
        <div
          role="alert"
          className="mt-5 rounded-md border border-[var(--danger)]/30 bg-[var(--danger-soft)] px-4 py-3 text-sm text-[var(--danger)]"
        >
          {error}
        </div>
      )}

      <div className="mt-8 grid gap-6 md:grid-cols-2">
        <form
          onSubmit={handleCreate}
          className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6"
        >
          <h2 className="flex items-center gap-2 font-display text-xl font-medium text-[var(--ink)]">
            <Plus className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            Host a new group
          </h2>
          <div className="mt-4 space-y-4">
            <div>
              <label htmlFor="grp-title" className="block text-sm font-medium">
                Session title
              </label>
              <input
                id="grp-title"
                type="text"
                required
                minLength={2}
                maxLength={120}
                placeholder="e.g. Friday Team Lunch"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="grp-budget" className="block text-sm font-medium">
                Total group budget (₹, optional)
              </label>
              <input
                id="grp-budget"
                type="number"
                min={1}
                placeholder={profile?.budget_inr ? `Default: ₹${profile.budget_inr}` : "No limit"}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              disabled={creating}
              className="inline-flex items-center gap-2 rounded-md bg-[var(--ink)] px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent)] disabled:opacity-50"
            >
              {creating ? "Creating..." : "Create group order"}
            </button>
          </div>
        </form>

        <form
          onSubmit={handleJoinRedirect}
          className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6"
        >
          <h2 className="flex items-center gap-2 font-display text-xl font-medium text-[var(--ink)]">
            <Users className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            Join with an invite
          </h2>
          <p className="mt-2 text-xs text-[var(--ink-secondary)]">
            Paste a shareable invitation link or token shared by the host.
          </p>
          <div className="mt-4 space-y-4">
            <div>
              <label htmlFor="grp-invite" className="block text-sm font-medium">
                Invite link or token
              </label>
              <input
                id="grp-invite"
                type="text"
                required
                placeholder="grp_..."
                value={inviteInput}
                onChange={(e) => setInviteInput(e.target.value)}
                className="mt-1.5 w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-3.5 py-2 font-mono text-xs"
              />
            </div>
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-md border border-[var(--border-strong)] bg-[var(--bg)] px-5 py-2.5 text-sm font-medium text-[var(--ink)] hover:border-[var(--accent)]"
            >
              Continue to join
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </form>
      </div>

      <section className="mt-10">
        <h2 className="font-display text-2xl font-normal text-[var(--ink)]">Your active groups</h2>
        {fetching ? (
          <p className="mt-4 text-sm text-[var(--ink-muted)]">Loading groups...</p>
        ) : groups.length === 0 ? (
          <p className="mt-4 rounded-lg border border-dashed border-[var(--border-strong)] px-6 py-8 text-center text-sm text-[var(--ink-secondary)]">
            No group orders yet. Create one above or join using an invite link.
          </p>
        ) : (
          <div className="mt-4 divide-y divide-[var(--border)] rounded-lg border border-[var(--border)] bg-[var(--surface)]">
            {groups.map((g) => (
              <Link
                key={g.id}
                href={`/groups/${encodeURIComponent(g.id)}`}
                className="flex flex-wrap items-center justify-between gap-4 px-5 py-4 transition-colors hover:bg-[var(--surface-muted)]/50"
              >
                <div>
                  <p className="font-medium text-[var(--ink)]">{g.title}</p>
                  <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
                    {g.city} · {g.participants.length} member
                    {g.participants.length === 1 ? "" : "s"} · Role:{" "}
                    <span className="capitalize">{g.viewer_role}</span> · Status:{" "}
                    <span className="capitalize">{g.status.replace("_", " ")}</span>
                  </p>
                </div>
                <div className="text-right">
                  <p className="font-mono text-sm font-medium text-[var(--ink)]">
                    {formatInrFromPaise(g.total_paise)}
                  </p>
                  {g.budget_paise != null && (
                    <p className="text-[11px] text-[var(--ink-muted)]">
                      Budget {formatInrFromPaise(g.budget_paise)}
                    </p>
                  )}
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
