import Image from "next/image";
import Link from "next/link";
import { ArrowRight, CheckCircle2, Lock, ShieldCheck, Terminal } from "lucide-react";

export default function HomePage() {
  return (
    <div className="bg-[var(--bg)]">
      {/* Editorial Hero */}
      <section className="mx-auto max-w-[1280px] px-4 pb-16 pt-12 sm:px-6 lg:px-8 lg:pb-24 lg:pt-20">
        <div className="grid items-center gap-12 lg:grid-cols-12 lg:gap-16">
          <div className="animate-enter lg:col-span-6">
            <p className="mb-4 font-mono text-xs uppercase tracking-[0.18em] text-[var(--accent)]">
              Authenticated MCP Ordering
            </p>
            <h1 className="font-display text-4xl font-normal leading-[1.08] text-[var(--ink)] sm:text-5xl lg:text-[58px]">
              Thoughtful food ordering,{" "}
              <span className="italic text-[var(--accent)]">verified</span> before every bite.
            </h1>
            <p className="mt-6 max-w-lg text-base leading-relaxed text-[var(--ink-secondary)]">
              Tell Genie what you feel like eating in English or Hinglish. Your dietary rules,
              allergen exclusions, budget limits, and explicit approvals are enforced deterministically
              by the backend — never trusted to a prompt alone.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                href="/signup"
                className="inline-flex items-center gap-2 rounded-md bg-[var(--ink)] px-5 py-3 text-sm font-medium text-white transition-colors hover:bg-[var(--accent)]"
              >
                Start ordering
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                href="/login"
                className="inline-flex items-center rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-5 py-3 text-sm font-medium text-[var(--ink)] transition-colors hover:bg-[var(--surface-muted)]"
              >
                Sign in
              </Link>
              <Link
                href="/mcp-guide"
                className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-[var(--ink-secondary)] underline underline-offset-4 hover:text-[var(--ink)]"
              >
                <Terminal className="h-4 w-4" aria-hidden="true" />
                Judge MCP guide
              </Link>
            </div>
          </div>

          <div className="animate-enter lg:col-span-6">
            <figure className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]">
              <div className="relative aspect-[4/3] w-full">
                <Image
                  src="/images/hero-thali.jpg"
                  alt="Overhead editorial view of crisp golden Mysore masala dosa with coconut chutney and sambar on warm ivory linen"
                  fill
                  priority
                  className="object-cover"
                />
              </div>
              <figcaption className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2.5 text-[11px] text-[var(--ink-muted)]">
                <span>South Indian spread · Mysore Masala Dosa</span>
                <span>Illustrative photography</span>
              </figcaption>
            </figure>
          </div>
        </div>
      </section>

      {/* Hairline-ruled architecture pillars */}
      <section className="border-t border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto max-w-[1280px] px-4 py-16 sm:px-6 lg:px-8">
          <div className="grid gap-10 md:grid-cols-3">
            <div>
              <ShieldCheck className="mb-4 h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              <h2 className="font-display text-xl font-medium text-[var(--ink)]">
                Deterministic guardrails
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-[var(--ink-secondary)]">
                Vegetarian, Jain, eggetarian, and non-veg rules plus allergen aliases and
                supplementary ingredient checks execute inside PostgreSQL-backed services.
              </p>
            </div>
            <div>
              <Lock className="mb-4 h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              <h2 className="font-display text-xl font-medium text-[var(--ink)]">
                Explicit checkout approval
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-[var(--ink-secondary)]">
                Single-use confirmations stay in HttpOnly cookies, bound to your cart version and
                price. Budget overrides and orders above ₹2,000 require separate acknowledgements.
              </p>
            </div>
            <div>
              <CheckCircle2 className="mb-4 h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
              <h2 className="font-display text-xl font-medium text-[var(--ink)]">
                Remote Streamable MCP
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-[var(--ink-secondary)]">
                Genie calls the exact same authenticated <code className="font-mono text-xs">/mcp</code>{" "}
                tools available to judges, with readable execution traces on every response.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Editorial Dish Strip */}
      <section className="border-t border-[var(--border)] bg-[var(--bg)]">
        <div className="mx-auto max-w-[1280px] px-4 py-16 sm:px-6 lg:px-8">
          <div className="grid gap-6 md:grid-cols-2">
            <figure className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]">
              <div className="relative aspect-[16/10] w-full">
                <Image
                  src="/images/dish-biryani.jpg"
                  alt="Saffron biryani in dark ceramic handi on ivory stone"
                  fill
                  className="object-cover"
                />
              </div>
              <figcaption className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2.5 text-xs text-[var(--ink-secondary)]">
                <span>120 restaurants · 3,000 catalog dishes across 6 cities</span>
                <span className="text-[11px] text-[var(--ink-muted)]">Illustrative photography</span>
              </figcaption>
            </figure>

            <figure className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]">
              <div className="relative aspect-[16/10] w-full">
                <Image
                  src="/images/dish-dessert.jpg"
                  alt="Golden gulab jamun in matte terracotta bowl beside saffron strands"
                  fill
                  className="object-cover"
                />
              </div>
              <figcaption className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2.5 text-xs text-[var(--ink-secondary)]">
                <span>Exact server-side dish prices · simulated live tracking</span>
                <span className="text-[11px] text-[var(--ink-muted)]">Illustrative photography</span>
              </figcaption>
            </figure>
          </div>
        </div>
      </section>
    </div>
  );
}
