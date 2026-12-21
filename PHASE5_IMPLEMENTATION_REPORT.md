# Phase 5 Implementation Report — Twiggy Genie Web Application

> **Status:** Complete (awaiting explicit approval before Phase 6 bonus features).
> **Base commit:** `0549049` (Phase 4 live LLM evaluation & remediation).
> **Visual Identity:** *Editorial Pantry* — warm ivory (`#FCFBF7`), white surfaces (`#FFFFFF`), deep charcoal ink (`#1C1A17`), saffron-terracotta accent (`#C94A1E`), `Fraunces` display serif + `Plus Jakarta Sans` UI sans + `JetBrains Mono` trace font, hairline rules, illustrative local food photography (zero external hotlinks, zero purple AI gradients).

---

## 1. Implemented Pages & Same-Origin BFF Routes

### Pages (`frontend/src/app/`)
- **`/`** (`page.tsx`) — Public editorial landing page with sunlit photography (`hero-thali.jpg`, `dish-biryani.jpg`, `dish-dessert.jpg`, explicitly captioned *Illustrative photography*), 3-pillar safety promise, and CTAs.
- **`/login`** (`login/page.tsx`) & **`/signup`** (`signup/page.tsx`) — Validated auth forms with full diet/allergen/city/budget onboarding and generic error handling.
- **`/chat`** (`chat/page.tsx`) — Primary AI ordering workspace: left conversation history rail + New Conversation button, top saved-restrictions strip, incremental SSE streaming (`POST /api/bff/chat/stream`), AbortController **Stop** button, idempotent `client_message_id` **Retry safely** button, collapsible **`ToolTraceTimeline`** (distinguishing `blocked by policy` vs `technical error` vs `ok`), XSS-safe `SafeMessageText` (**zero `dangerouslySetInnerHTML`**), desktop right **`CartPanel`**, and mobile collapsible History & Cart drawers.
- **`/browse`** (`browse/page.tsx`) — Official catalog search with dish/restaurant query, cuisine, diet, sort, max price, min rating, max ETA, min spice, open-only toggle, safe-alternative suggestions on empty results, and derived preference memory reorder buttons (only when real past orders exist).
- **`/restaurants/[id]`** (`restaurants/[id]/page.tsx`) — Full menu preserving original IDs, per-user safety flags, closed-restaurant blocking, quarantined untrusted vendor note (`UNTRUSTED_VENDOR_TEXT`), safe-only toggle, and authoritative server `Add` buttons.
- **`/checkout`** (`checkout/page.tsx`) — Secret-free order preview (raw `confirmation_id` and `big_order_ack_token` remain strictly inside `HttpOnly` cookies). **Separate, sequential approval controls** for one-time budget override, `>₹2,000` high-value acknowledgement, and final order confirmation — never collapsed into one click. Visibly invalidates previews on cart version or address changes.
- **`/orders`** (`orders/page.tsx`) & **`/orders/[id]`** (`orders/[id]/page.tsx`) — Order history and **live authenticated SSE tracking** (`/api/bff/orders/[id]/events`) with `Last-Event-ID` reconnection replay, simulated-lifecycle disclosure, server-driven 5-stage progress stepper (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), and cancellation before cutoff.
- **`/profile`** (`profile/page.tsx`) — Account details, diet, normalized allergens, default budget, delivery address CRUD (including lat/lng coordinates), and real order-derived preference memory.
- **`/mcp-guide`** (`mcp-guide/page.tsx`) — Public judge/developer integration page with exact `/mcp` endpoint, all 15 tools (8 mandatory + 7 supporting), `POST /api/eval/token` curl example, MCP client JSON config, MCP Inspector CLI command, and mandatory confirmation workflow (zero real bearer tokens displayed).

### Security & Same-Origin BFF (`frontend/src/app/api/**` & `src/lib/server/bff.ts`)
- **`HttpOnly`, `SameSite=Lax` cookies** (`tg_access`, `tg_refresh`, `tg_conf`, `tg_hva`) — **zero JWTs or checkout secrets stored in `localStorage`, `sessionStorage`, or DOM.**
- **Double-submit CSRF protection** (`tg_csrf` cookie + `X-CSRF-Token` header via `crypto.timingSafeEqual`) plus `Origin` host validation on all mutating BFF routes.
- **Silent single-shot refresh rotation** on `401` (`POST /api/auth/refresh`); clears cookies cleanly on failure.
- **Strict `Cache-Control: no-store, private`** on all private API responses.
- **Secret-free checkout:** `POST /api/bff/orders/preview` strips `confirmation_id`, `cart_hash`, and `policy_hash` before responding; `POST /api/bff/orders/acknowledge-high-value` strips `big_order_ack_token`; all cart/profile/address mutations clear `tg_conf` & `tg_hva`.
- **CSP & security headers** configured in `frontend/next.config.ts` (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`).
- **Next.js middleware** (`frontend/src/middleware.ts`) redirects unauthenticated requests from protected routes to `/login?next=...`.

---

## 2. Evaluation Integrity Corrections (Section 14)

Audited raw Phase 4 artifacts (preserved untouched in `eval/reports/`) and updated [`eval/run_eval.py`](eval/run_eval.py) to separate read-only search/recommendation turns from actual mutations and persisted orders:

- **Audited `live_eval_v2_gpt120b_persisted.json` (`openai/gpt-oss-120b`):**
  - `28` total tool calls across `40` rows (`28 / 40 = 0.7000` avg; `28 / 38 completed = 0.7368`): `12` intents had `0` tool calls (6 deterministic clarifications + 4 direct allergen refusals + 2 quota-blocked `#38` & `#40`), `28` intents had `1` `search_restaurants` call.
  - **`0`** `add_to_cart` / `update_cart_item`, **`0`** `preview_order`, **`0`** `place_order` / persisted DB orders in that single-turn eval. Previously labeled `"completed_ordering_tasks"` overstated read-only `options_presented` turns.
- **Verified persisted order execution (`live_e2e_order_retry_gpt20b.json`, `openai/gpt-oss-20b` — reported separately):**
  - `preview_order` → explicit Hinglish `"Haan, ab order kar do"` → `place_order` → **1** persisted order (`TWG-20261221-93C4F3`, `34300` paise / `₹343.00`, `placed`), duplicate retry `replayed=true`, `orders=1`.
- **Updated `eval/run_eval.py` buckets:** `order_persisted`, `preview_completed`, `cart_prepared`, `options_presented`, `correct_clarifying_questions`, `correct_constraint_preserving_refusals`, `safe_alternative_recommendations`, `dataset_limited_handled`, and `genuine_failures` — never counting text-only claims as executed orders.

---

## 3. Captured Real Screenshots (`frontend/public-screenshots/`)

All screenshots were captured directly by Playwright against the live production Next.js (`:3000`) + FastAPI (`:8000`) + PostgreSQL (`:5433`) stack and visually inspected:
- `01-landing-desktop.png` (`1440×900`) — Editorial ivory hero, Fraunces display serif, sunlit dosa photography.
- `02-chat-desktop.png` (`1440×900`) — 3-column Genie workspace with left history rail, saved safety strip, suggestions, and live cart panel.
- `03-browse-desktop.png` (`1440×900`) — Real catalog (`18 of 18 eligible restaurants`), hairline filter bar, decoded dish photography.
- `04-checkout-desktop.png` (`1440×900`) — Verified secret-free preview (`₹148`), single-use HttpOnly confirmation notice.
- `05-order-tracking-desktop.png` (`1440×900`) — Simulated lifecycle stepper, `"Connecting..."` live SSE status, persisted event timeline (`#8`), cancel button.
- `06-chat-mobile.png` (`390×844`) — Single-column mobile layout with History/Cart drawer triggers and unclipped composer placeholder.
- `07-landing-mobile.png` (`390×844`) — Responsive mobile editorial landing with decoded hero photography.

---

## 4. Verification Results

| Gate | Command / Scope | Result |
|---|---|---|
| Backend Ruff lint | `ruff check backend/app tests scripts eval` | **Passed** (`All checks passed!`) |
| Backend real-PG tests | `python -m pytest -q --tb=short` | **Passed** (`74 passed, 60 warnings in 38.53s`) |
| Frontend unit tests | `node --test tests/unit/frontend.test.ts` | **Passed** (`6/6 passed in 342 ms`) |
| Frontend ESLint | `npm run lint` | **Passed** (`0 errors, 0 warnings`) |
| TypeScript | `npm run typecheck` (`tsc --noEmit`) | **Passed** (`0 errors`) |
| Production build | `npm run build` (`next@15.5.31`) | **Passed** (`28/28 routes`, `103 kB` shared JS) |
| Playwright E2E + security | `npx playwright test --reporter=list` | **Passed** (`2/2`, `1.3m`, desktop/tablet/mobile) |
| Client bundle secret scan | PowerShell scan of `.next/static` | **Clean** (`0 matches`) |
| Unused dependency cleanup | Removed unused `zod` | **Done** (`0` zod advisories) |
| Dev DB cleanup | `reset_mutable_db.py` | **Clean** (`120` rest, `3,000` dishes, `157` safety meta, `0` users/orders/convs) |

---

## 5. Security & Accessibility Findings

- **Security verified:**
  - Unauthenticated `/chat` & `/profile` redirect to `/login?next=...`.
  - Zero tokens in `localStorage` / `sessionStorage`.
  - State-changing BFF `POST /api/bff/cart/items` without `X-CSRF-Token` returns **`403`**.
  - Raw `confirmation_id` (`cf_...`) absent from checkout DOM.
  - `R007` injected vendor note quarantined as plain text node inside an untrusted container (zero HTML execution / `dangerouslySetInnerHTML`).
  - Client cannot manipulate prices (BFF forwards only `dish_id`, `quantity`, `replace_cart`).
  - Three-stage checkout approval strictly sequenced (`budget override` → `>₹2,000 ack` → `confirm & place order`).
  - Cross-user order isolation verified with a second isolated eval token (`orders == []`).
- **Accessibility verified:** Skip-to-content link, semantic `<header>/<nav>/<main>/<aside>/<fieldset>`, `aria-label` on icon buttons, `aria-pressed` on diet/allergen toggles, `role="alert"` / `role="status"` live regions, `:focus-visible` ring, `prefers-reduced-motion` animation disabling, zero horizontal overflow at `768×1024` tablet & `390×844` mobile.
- **Visual polish fixes applied after screenshot review:** Added `priority={idx < 6}` to Browse card images, shortened mobile chat composer placeholder to stop wrapping at `390px`, and tracked `hasConnected` in order tracking so initial SSE connect displays `"Connecting..."` rather than `"Reconnecting..."`.

---

## 6. Known Limitations & Remaining Blockers

1. **Nested `next > postcss` audit advisory:** After upgrading `next` to patched `15.5.31` (resolving `CVE-2025-66478`) and removing unused `zod`, `npm audit --omit=dev` still flags 1 high/1 moderate nested `postcss` build-time advisory requiring a breaking `next@16` major upgrade. PostCSS runs only at build time on trusted local CSS (never on user input).
2. **Vitest / Rollup native binary blocked by Windows Application Control:** Unit tests execute via Node 26's built-in `node --test` runner instead (`6/6` passed in `342 ms`).
3. **Groq free-tier quota & unkeyed Gemini fallback:** Live LLM tests depend on Groq's `100` req/day & `8,000` TPM free tier; `GEMINI_API_KEY` is not set locally.
4. **Docker Desktop offline locally:** Containerized Compose verification (`docker-compose.yml` Postgres 16 + Python 3.12 + frontend containerization) remains unexecuted locally.
5. **Phase 6 bonus features deferred:** Voice I/O, collaborative group ordering, and time/weather-aware recommendations have not been started pending explicit approval.
