"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Menu, ShoppingBag, User, WifiOff, X } from "lucide-react";
import { useAuth } from "./AuthProvider";
import { useCart } from "./CartProvider";

const AUTH_NAV = [
  { href: "/chat", label: "Genie" },
  { href: "/browse", label: "Browse" },
  { href: "/groups", label: "Groups" },
  { href: "/orders", label: "Orders" },
  { href: "/mcp-guide", label: "MCP Guide" },
];

export function SiteHeader() {
  const pathname = usePathname();
  const router = useRouter();
  const { profile, logout, offline, sessionExpired } = useAuth();
  const { cart } = useCart();
  const [mobileOpen, setMobileOpen] = useState(false);

  const itemCount = cart?.item_count ?? 0;

  const handleLogout = async () => {
    await logout();
    setMobileOpen(false);
    router.push("/login");
  };

  return (
    <>
      {offline && (
        <div
          role="status"
          className="flex items-center justify-center gap-2 bg-[var(--ink)] px-4 py-2 text-xs text-white"
        >
          <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
          You appear to be offline. Reconnecting automatically when your network returns.
        </div>
      )}
      {sessionExpired && !profile && pathname !== "/login" && pathname !== "/signup" && (
        <div
          role="alert"
          className="flex items-center justify-center gap-3 border-b border-[var(--border)] bg-[var(--warn-soft)] px-4 py-2 text-xs text-[var(--warn)]"
        >
          <span>Your session expired. Please sign in again to continue ordering safely.</span>
          <Link
            href={`/login?next=${encodeURIComponent(pathname)}`}
            className="font-semibold underline underline-offset-2"
          >
            Sign in
          </Link>
        </div>
      )}
      <header className="sticky top-0 z-40 border-b border-[var(--border)] bg-[var(--bg)]/95 backdrop-blur-sm">
        <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-2 px-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-4 lg:gap-8">
            <Link
              href={profile ? "/chat" : "/"}
              className="flex items-baseline gap-2 whitespace-nowrap text-[var(--ink)]"
            >
              <span className="font-display text-xl font-medium tracking-tight">Twiggy</span>
              <span className="font-display text-xl italic text-[var(--accent)]">Genie</span>
            </Link>

            <nav aria-label="Primary navigation" className="hidden items-center gap-1 md:flex">
              {(profile ? AUTH_NAV : [{ href: "/mcp-guide", label: "MCP Guide" }]).map((item) => {
                const active =
                  pathname === item.href ||
                  (item.href !== "/" && pathname.startsWith(`${item.href}/`));
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`whitespace-nowrap rounded-md px-2 py-1.5 text-sm transition-colors lg:px-3 ${
                      active
                        ? "bg-[var(--surface-muted)] font-medium text-[var(--ink)]"
                        : "text-[var(--ink-secondary)] hover:bg-[var(--surface-muted)]/60 hover:text-[var(--ink)]"
                    }`}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="hidden shrink-0 items-center gap-1.5 md:flex lg:gap-3">
            {profile ? (
              <>
                <Link
                  href="/checkout"
                  aria-label={`Cart with ${itemCount} items`}
                  className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-sm font-medium text-[var(--ink)] transition-colors hover:border-[var(--border-strong)] lg:gap-2 lg:px-3"
                >
                  <ShoppingBag className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                  <span>Cart</span>
                  {itemCount > 0 && (
                    <span className="inline-flex min-w-5 items-center justify-center rounded-sm bg-[var(--accent)] px-1.5 py-0.5 text-xs font-semibold text-white">
                      {itemCount}
                    </span>
                  )}
                </Link>
                <Link
                  href="/profile"
                  className={`inline-flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm transition-colors ${
                    pathname === "/profile"
                      ? "bg-[var(--surface-muted)] font-medium text-[var(--ink)]"
                      : "text-[var(--ink-secondary)] hover:bg-[var(--surface-muted)]/60 hover:text-[var(--ink)]"
                  }`}
                >
                  <User className="h-4 w-4" aria-hidden="true" />
                  <span className="max-w-[84px] truncate lg:max-w-[140px]">{profile.full_name}</span>
                </Link>
                <button
                  type="button"
                  onClick={handleLogout}
                  className="whitespace-nowrap rounded-md px-2 py-1.5 text-sm text-[var(--ink-muted)] transition-colors hover:text-[var(--ink)] lg:px-2.5"
                >
                  Sign out
                </button>
              </>
            ) : (
              <>
                <Link
                  href="/login"
                  className="rounded-md px-3 py-1.5 text-sm font-medium text-[var(--ink-secondary)] transition-colors hover:text-[var(--ink)]"
                >
                  Sign in
                </Link>
                <Link
                  href="/signup"
                  className="rounded-md bg-[var(--ink)] px-4 py-1.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent)]"
                >
                  Create account
                </Link>
              </>
            )}
          </div>

          <button
            type="button"
            aria-label={mobileOpen ? "Close menu" : "Open menu"}
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen((v) => !v)}
            className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-[var(--border)] text-[var(--ink)] md:hidden"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>

        {mobileOpen && (
          <div className="border-t border-[var(--border)] bg-[var(--surface)] px-4 py-4 md:hidden">
            <nav aria-label="Mobile navigation" className="flex flex-col gap-1">
              {(profile
                ? [
                    ...AUTH_NAV,
                    { href: "/checkout", label: `Cart & Checkout (${itemCount})` },
                    { href: "/profile", label: "Profile & Safety" },
                  ]
                : [
                    { href: "/mcp-guide", label: "MCP Guide" },
                    { href: "/login", label: "Sign in" },
                    { href: "/signup", label: "Create account" },
                  ]
              ).map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  className={`rounded-md px-3 py-2.5 text-sm font-medium ${
                    pathname === item.href
                      ? "bg-[var(--surface-muted)] text-[var(--ink)]"
                      : "text-[var(--ink-secondary)]"
                  }`}
                >
                  {item.label}
                </Link>
              ))}
              {profile && (
                <button
                  type="button"
                  onClick={handleLogout}
                  className="mt-2 rounded-md border border-[var(--border)] px-3 py-2 text-left text-sm text-[var(--danger)]"
                >
                  Sign out
                </button>
              )}
            </nav>
          </div>
        )}
      </header>
    </>
  );
}
