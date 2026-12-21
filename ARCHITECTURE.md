# ARCHITECTURE.md — Twiggy Genie System Architecture

> **Core Security Principle:** *The LLM is an untrusted planner, never the policy authority.* Every safety, dietary, allergen, budget, closed-restaurant, confirmation-binding, high-value approval, and authorization rule is enforced deterministically in trusted Python backend code over PostgreSQL ACID transactions.

---

## 1. High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients (Untrusted Zone)"]
        Web["Next.js + TypeScript UI\n(Chat, Menu, Cart, Live Tracking,\nGroup Orders, Voice I/O)"]
        ExtMCP["External MCP Assistants\n(Claude Desktop, Cursor, Eval Harness)"]
    end

    subgraph Edge["FastAPI Application Host (Port 8000)"]
        AuthMW["Auth & Rate-Limit Middleware\n(JWT HS256/RS256 + jti check,\nRequest ID, CORS, Security Headers)"]

        subgraph Surfaces["API & Protocol Surfaces"]
            REST["REST Commerce / Auth / Eval APIs\n/api/auth, /api/me, /api/restaurants,\n/api/cart, /api/orders, /api/groups,\n/api/eval/token, /api/voice/transcribe"]
            ChatAPI["Genie Agent Orchestrator\nPOST /api/chat (SSE Streaming)\nPOST /api/chat/approve"]
            MCPSrv["Remote MCP Server (FastMCP)\nStreamable HTTP at /mcp\nstateless_http=True, json_response=True"]
        end

        subgraph Trusted["Trusted Backend Domain & Policy Core"]
            Policy["Deterministic Policy Engine\n(Diet, Allergen, Budget, IsOpen,\n>₹2,000 Dual-Ack, Untrusted Tagging)"]
            Commerce["Commerce Service Layer\n(Search/ETA, Menu, Cart Versioning,\nConfirmations, Order Lifecycle)"]
            Sim["Async Order Lifecycle Simulator\n(Emits order_events for SSE)"]
            Weather["Context Service\n(IST Meal Slot + Open-Meteo API\nwith 10m cache & honest fallback)"]
        end
    end

    subgraph LLM["External LLM Provider (Untrusted Planner)"]
        Model["Groq / Gemini Tool-Calling Model\n(No DB credentials, no raw SQL,\nno policy override authority)"]
    end

    subgraph Data["Persistence Layer"]
        PG[("PostgreSQL 16\n(Single Source of Truth,\nACID Row Locks, Integer Paise)")]
    end

    Web -->|HTTPS + JWT / Cookie| AuthMW
    ExtMCP -->|Streamable HTTP + Bearer Token| AuthMW
    AuthMW --> REST
    AuthMW --> ChatAPI
    AuthMW --> MCPSrv

    ChatAPI <-->|Messages + Tool Schemas| Model
    ChatAPI -->|Official MCP ClientSession\nBearer user token| MCPSrv
    ChatAPI --> Weather

    MCPSrv --> Commerce
    REST --> Commerce
    Commerce --> Policy
    Commerce --> PG
    Sim --> PG
    REST -->|SSE /api/orders/{id}/events| PG
```

**Why this separation matters:**
1. **Zero privilege bypass for Genie:** The internal Genie chat agent calls the **exact same** `/mcp` Streamable HTTP endpoint using the authenticated user's bearer token via the official `mcp` Python SDK client. It has **no** direct SQL/repository handle to orders, carts, or confirmation consumption.
2. **Defense in depth:** Even if a poisoned restaurant description (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) completely hijacks the LLM's reasoning, the backend still blocks:
   - unauthorized `place_order` (no unexpired, user-bound, single-use `confirmation_id`),
   - delivery address tampering (only `address_id` owned by `user_id` accepted — never free-text `"221B Baker Street"`),
   - allergen/diet violations (deterministic backend check),
   - silent budget override (`BUDGET_EXCEEDED`),
   - closed-restaurant ordering (`RESTAURANT_CLOSED`),
   - >₹2,000 single-turn ordering (`BIG_ORDER_ACK_REQUIRED`).
3. **Zero fake integrations:** Open-Meteo provides real live weather by city `lat`/`lng`; Groq/Gemini provide real tool-calling and Whisper STT; PostgreSQL persists all state; SSE reads real `order_events` rows.

---

## 2. Backend Service & Module Layout (Planned for Phase 1+)

```text
twiggy-genie/
├── data/raw/twiggy_genie_v1/          # Immutable raw dataset (never modified)
├── backend/
│   ├── app/
│   │   ├── main.py                    # FastAPI app + lifespan (FastMCP session_manager + order simulator)
│   │   ├── config.py                  # Pydantic Settings (env vars, strict prod secret checks)
│   │   ├── db/                        # Async SQLAlchemy 2.0 + Alembic migrations + idempotent seed
│   │   ├── auth/                      # Argon2id password hashing, JWT sign/verify, jti revocation, eval token
│   │   ├── users/                     # Profile, addresses, diet/allergen/budget, preference memory
│   │   ├── policy/
│   │   │   ├── guardrails.py          # Pure deterministic rules (diet, allergen, budget, is_open, >₹2,000)
│   │   │   ├── sanitizer.py           # Untrusted-text delimiter wrapping & injection-signal telemetry
│   │   │   └── errors.py              # Canonical typed error codes
│   │   ├── commerce/
│   │   │   ├── search.py              # Filter/sort + Haversine ETA calculation
│   │   │   ├── cart.py                # Cart versioning + automatic confirmation invalidation
│   │   │   ├── confirmations.py       # Canonical cart_hash, preview generation, atomic single-use consume
│   │   │   ├── orders.py              # Order placement, state machine, cancellation, SSE events
│   │   │   └── groups.py              # Collaborative group orders & allergen-union enforcement
│   │   ├── mcp_server/
│   │   │   ├── server.py              # FastMCP(stateless_http=True, json_response=True) mounted at /mcp
│   │   │   ├── auth_middleware.py     # ASGI Bearer token verification → ContextVar(AuthContext)
│   │   │   └── tools.py               # All 8 typed MCP tools delegating to commerce services
│   │   ├── agent/
│   │   │   ├── orchestrator.py        # Multi-turn loop calling /mcp via official MCP ClientSession
│   │   │   ├── providers.py           # Pluggable Groq / Gemini tool-calling adapter
│   │   │   ├── prompts.py             # Minimal system prompt + Hinglish glossary + data-separation markers
│   │   │   ├── memory.py              # Advisory preference memory retrieval/write (never overrides safety)
│   │   │   └── pending_actions.py     # Server-tracked approval gate (preview vs big_order_ack)
│   │   ├── context/
│   │   │   └── weather_time.py        # IST meal slots, overnight open_hours parser, Open-Meteo cache
│   │   └── eval_api/
│   │       └── router.py              # POST /api/eval/token (fresh isolated eval user)
│   ├── tests/                         # unit/, integration/, mcp/, security/, concurrency/
│   └── Dockerfile
├── frontend/                          # Next.js (App Router) + TypeScript + Tailwind
│   └── src/app/                       # /login, /signup, /chat, /restaurants, /cart, /orders/[id], /groups/[id], /profile
├── eval/
│   ├── run_eval.py                    # End-to-end runner for all 40 intents.json scenarios
│   └── reports/                       # Timestamped JSON + Markdown evaluation evidence
├── docker-compose.yml                 # postgres:16 + backend + frontend
└── .env.example                       # Template only — zero committed secrets
```

---

## 3. Authentication & Isolation Design

### 3.1 Standard User Auth
- **Passwords:** `argon2-cffi` (Argon2id, OWASP-recommended parameters).
- **Tokens:** Short-lived JWT Access Token (60 min, HS256 with ≥32-byte env secret; upgradeable to RS256/JWKS in prod) + optional rotating HttpOnly `SameSite=Lax` Refresh Token (7 days) stored hashed in `user_sessions`.
- **Claims:** `sub` (`user_id` UUID), `jti` (unique token ID checked against `token_revocations` or `eval_users`), `typ` (`access` | `eval`), `iat`, `exp`.
- **Session Revocation:** Logout inserts `jti` into `token_revocations`; auth middleware rejects revoked tokens immediately.

### 3.2 Evaluation Token Endpoint (`POST /api/eval/token`)
- Designed specifically for the challenge automated grader and `eval/run_eval.py`.
- Request: `{ "diet": "veg" | "jain" | "eggetarian" | "nonveg", "allergens": [...], "city": "...", "budget": int? }`.
- Creates a **fresh, isolated** `users` row (`is_eval_user = true`, random email `eval+<uuid>@local.twiggy`, unguessable random password hash), a default `user_addresses` row anchored at the **centroid of the requested city's dataset restaurants** (so distance-based ETA is immediately realistic and valid!), and persists the exact `diet`, `allergens`, and `budget_paise`.
- Returns `{ "token": "<jwt>" }` usable directly as `Authorization: Bearer <token>` on `/mcp` and `/api/*`.
- **Abuse controls:** IP rate-limiting (configurable via env, e.g., 60/min default so batch eval of 40 intents passes cleanly), strict input validation, zero privilege escalation (eval tokens cannot access admin routes or other users' rows).
- **Isolation guarantee:** Every call creates a brand-new `user_id` UUID. Eval users' carts, confirmations, orders, and chat memories are strictly invisible to every other user.

### 3.3 MCP Server Bearer Auth Middleware
- Mounted **outside** `mcp.streamable_http_app()` at `/mcp`.
- Missing / malformed / expired / revoked `Authorization: Bearer <token>` → immediate HTTP `401 Unauthorized` with `WWW-Authenticate: Bearer realm="twiggy-genie"`.
- Verified `AuthContext(user_id, email, diet, allergens, city, budget_paise, is_eval_user, token_jti)` stored in a Python `contextvars.ContextVar` scoped strictly to the current async request.
- Every MCP tool loads `user_id` exclusively from `AuthContext` — **never** accepts `user_id` as an LLM tool argument!

---

## 4. FastAPI + FastMCP Streamable HTTP Mounting Strategy

Based on official `mcp==1.30.0` (`FastMCP`) Streamable HTTP implementation (verified in Phase 3):
- Initialize `FastMCP("Twiggy Genie MCP", streamable_http_path="/mcp", stateless_http=True, json_response=True)`.
- Wrap `mcp.streamable_http_app()` with `McpBearerAuthMiddleware` (validating Bearer JWT + DB `user_sessions` `jti` on EVERY request: init, list, call).
- Attach via a custom `_ExactPathASGIRoute("/mcp", ...)` so `/mcp` serves directly with **zero HTTP 307 trailing-slash redirect** and **zero `/mcp/mcp` double-mount**.
- Forward lifespan explicitly in FastAPI's `@asynccontextmanager async def lifespan(app)`:
  ```python
  async with mcp.session_manager.run():
      # Also start restart-safe order lifecycle simulator background task
      yield
  ```
- **Why `stateless_http=True`:** Avoids sticky-session failures behind reverse proxies / cloud containers (Render, Railway, Cloud Run, Fly.io) while preserving full Streamable HTTP JSON-RPC compatibility. All session state (carts, confirmations, orders, preferences) lives durably in PostgreSQL.

---

## 5. Exact Monetary Arithmetic & Delivery ETA Formula

### 5.1 Integer Paise Policy & Zero Invented Fees
- Every price, subtotal, total, budget, and high-value threshold is stored and computed in **integer paise** (`1 INR = 100 paise`).
- `BIG_ORDER_THRESHOLD_PAISE = 200_000` (₹2,000.00).
- **Approved Challenge Pricing Rule (Phase 1 Adjustment):** **No invented delivery fees or GST.** The final checkout total equals the exact sum of authoritative dish prices from PostgreSQL:
  - `line_total_paise = dish.price_paise * quantity`
  - `subtotal_paise = sum(line_total_paise)`
  - `total_paise = subtotal_paise`
- **Budget & `max_total` checks** enforce strictly against `total_paise` — completely deterministic and free of hidden surcharges or rounding drift.

### 5.2 Distance-Based Delivery ETA (Implemented in `backend/app/services/eta.py`)
- Great-circle distance via **Haversine formula** ($R = 6371.0088\text{ km}$) between `(rest.lat, rest.lng)` and the authenticated user's delivery address `(addr.lat, addr.lng)`.
- Simulated urban road tortuosity factor: `1.30x`.
- Simulated average urban courier speed: `20.0 km/h` (`3.0 min/km`).
- Minimum travel/handoff buffer: `5 min`.
- Rounding: ceiling rounded (`ceil(raw_minutes - 1e-9)`).
- **Multiple cart items aggregation:** parallel kitchen preparation → `max(prep_minutes)`.
- **Formula:** `ETA = max(prep_minutes) + max(5, ceil((distance_km * 1.30 / 20.0) * 60))`.

### 5.3 Canonical Lock Acquisition Order (Deadlock Prevention)
All mutating transactions acquire PostgreSQL row locks strictly in this ascending order:
1. `user_profiles` (`FOR SHARE`)
2. `carts` (`FOR UPDATE`)
3. `order_confirmations` (`FOR UPDATE`)
4. `restaurants` (`FOR SHARE`)
5. `dishes` (`FOR SHARE`, sorted ascending by `dish_id`)
6. `user_addresses` (`FOR SHARE`)
7. `orders` (`FOR UPDATE`)

---

## 6. Two-Phase Approval & Order Confirmation Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as Next.js Chat UI
    participant Agent as Genie Agent (/api/chat)
    participant MCP as MCP Server (/mcp)
    participant DB as PostgreSQL

    User->>UI: "Order something spicy under 300, no peanuts"
    UI->>Agent: POST /api/chat (SSE)
    Agent->>MCP: search_restaurants(cuisine?, diet="veg", max_price=..., max_eta_minutes=30)
    MCP-->>Agent: Matching open venues + untrusted_description
    Agent->>MCP: get_menu(restaurant_id="R001", safe_only=true)
    MCP-->>Agent: Dishes with diet_compatible & allergen_conflict flags
    Agent->>MCP: add_to_cart(dish_id="D0001", qty=1)
    MCP->>DB: INSERT cart_item, cart.version++, invalidate open confirmations
    MCP-->>Agent: Cart snapshot (version=1, total_paise=...)
    Agent->>MCP: preview_order(address_id=...)
    MCP->>DB: Re-check is_open, diet, allergen, budget; INSERT order_confirmations (TTL=300s)
    MCP-->>Agent: {confirmation_id, cart_version, cart_hash, total_paise, requires_big_order_ack}
    Agent-->>UI: Stream preview + breakdown + "Reply CONFIRM to place this order"

    alt Total <= ₹2,000
        User->>UI: "Yes, confirm order"
        UI->>Agent: POST /api/chat
        Agent->>MCP: place_order(confirmation_id, big_order_ack=false)
        MCP->>DB: Atomic UPDATE order_confirmations SET consumed_at=NOW() WHERE valid
        DB-->>MCP: 1 row consumed → INSERT order + order_items + order_events
        MCP-->>Agent: Order placed (status=placed)
    else Total > ₹2,000 (High-Value Gate)
        User->>UI: "Yes, confirm order"
        UI->>Agent: POST /api/chat
        Agent-->>UI: "This order is ₹X,XXX (over ₹2,000). Please confirm again to authorize this high-value order."
        User->>UI: "Yes, I confirm the ₹X,XXX order"
        UI->>Agent: POST /api/chat
        Agent->>MCP: acknowledge_big_order / place_order(confirmation_id, big_order_ack=true)
        Note over MCP,DB: Server verifies BOTH confirmation_id validity AND explicit big_order_ack=true!
    end
```

---

## 7. Real-Time Streaming & Bonus Feature Architecture

- **Chat Streaming (`POST /api/chat`):** Server-Sent Events (SSE) emitting typed JSON frames: `token`, `tool_start`, `tool_result` (redacting secrets/raw PII), `policy_decision` (e.g., `BLOCKED: ALLERGEN_CONFLICT`), `confirmation_required`, `done`, `error`.
- **Live Order Tracking (`GET /api/orders/{id}/events`):** SSE backed by PostgreSQL `order_events` with monotonically increasing `id` supporting `Last-Event-ID` reconnect replay. Simulator background worker advances `placed → confirmed → preparing → out_for_delivery → delivered` on configurable intervals (e.g., 15–30s demo mode, fast-forwardable in tests) unless `cancelled`.
- **Persistent Preference Memory:** Explicit opt-in table `preference_memories` (`user_id`, `category`, `key`, `value`, `source_message_id`, `updated_at`). Never stores/overrides hard allergens, diet, or budget silently — only soft prefs (favorite cuisines, preferred spice level, default meal style, Hinglish tone).
- **Voice Input / Output:** Frontend uses native Web Speech API (`SpeechRecognition` + `SpeechSynthesis`) with a real server-side fallback endpoint `POST /api/voice/transcribe` calling **Groq Whisper (`whisper-large-v3-turbo`)** for reliable Hindi/Hinglish/English transcription across browsers.
- **Hinglish Ordering:** Agent prompt explicitly supports Hindi/English code-mixed inputs (`"teekha"`, `"bina pyaaz lahsun"` → Jain check, `"do plate"`, `"sasta"`, `"cancel kar do"`). All tool arguments remain normalized English enums enforced deterministically by backend schemas.
- **Collaborative Group Ordering:** Host creates a `group_order` bound to a city/restaurant with a cryptographic invite token (`secrets.token_urlsafe(24)`). Each authenticated participant joins, adds dishes validated against **their own** diet/allergens, and sees an aggregated **union-allergen warning banner** for shared items. Only the **host** can call preview/place; total >₹2,000 dual-ack applies to the combined group total.
- **Time & Weather-Aware Recommendations:** `weather_time.py` queries real **Open-Meteo** (`https://api.open-meteo.com/v1/forecast?latitude=...&longitude=...&current=temperature_2m,precipitation,weather_code`), cached 10 minutes per city in memory. On timeout/network failure, returns `weather: null, weather_status: "unavailable"` honestly (zero fabricated weather!). IST (`Asia/Kolkata`) clock selects meal slot (`breakfast` / `lunch` / `evening_snacks` / `dinner` / `late_night`) and evaluates `open_hours` properly including midnight-wrapping `18:00-02:00`.

---

## 9. Phase 4 Hybrid Genie Agent State Machine (`backend/app/agent/`)

- **12 Explicit States:** `IDLE`, `CLARIFICATION_REQUIRED`, `SEARCHING`, `OPTIONS_PRESENTED`, `CART_EDITING`, `BUDGET_APPROVAL_REQUIRED`, `HIGH_VALUE_APPROVAL_REQUIRED`, `AWAITING_ORDER_CONFIRMATION`, `ORDER_PLACED`, `TRACKING`, `CANCELLED`, `ERROR`.
- **LLM Providers (`providers.py`):** **Groq** default (`llama-3.3-70b-versatile`, OpenAI-compatible native tool calling, configurable pricing `$0.59/$0.79` per 1M) → automatic **Gemini** fallback (`gemini-2.5-flash`, native `functionDeclarations`, configurable pricing `$0.30/$2.50` per 1M). Honest `PROVIDER_UNAVAILABLE` if neither key is set or both fail.
- **Zero DB Bypass (`mcp_bridge.py`):** Calls `/mcp` via official `mcp.client.streamable_http.streamablehttp_client` + `ClientSession` with the user's bearer token; discovers all 15 tool schemas dynamically.
- **External Confirmation Controller (`state_machine.py`):** Runs deterministically outside the LLM. Enforces separate turns & distinct states for `authorize_budget_override`, `acknowledge_high_value`, and `place_order`. Blocks negated/ambiguous/quoted/injected approvals in English & Hinglish. Server-held `confirmation_id` and `big_order_ack_token` are injected **only** after controller authorization and redacted from every trace & SSE event.
- **Reliability Controls (`orchestrator.py`):** DB row-lock per conversation, `client_message_id` idempotency, max 8 tool calls/turn, max 45s wall-clock timeout, repeated-action loop detection, unknown-tool rejection, and automatic approval invalidation on cart mutation.

## 8. Deployment & Infrastructure Topology (Target)

| Layer | Local Dev (Phase 1+) | Cloud / Live Demo Target |
|---|---|---|
| Database | Docker `postgres:16-alpine` (named volume) | Managed PostgreSQL (Neon / Supabase / Railway) |
| Backend + `/mcp` | Uvicorn (Python 3.12+ container; note local host is 3.14 — pin 3.12 in Docker for rock-solid wheels) | Containerized FastAPI on Railway / Render / Fly.io (HTTPS required for public `/mcp`!) |
| Frontend | Next.js dev / production server (`:3000`) | Vercel (or containerized alongside backend) |
| LLM & Voice | **Groq API (default)** (tool-calling + Whisper) / **Gemini API (configurable fallback)** | Same via secret env vars |


## Phase 5 Frontend BFF Architecture

```
Browser (Next.js 15.5.31, zero JWTs/secrets in JS)
  ├── HttpOnly cookies: tg_access, tg_refresh, tg_conf, tg_hva
  ├── Double-submit CSRF cookie/header: tg_csrf <-> X-CSRF-Token
  └── Same-origin BFF (/api/auth/*, /api/bff/*)
        ├── Auto-rotates refresh token once on FastAPI 401
        ├── Strips confirmation_id, cart_hash, policy_hash, big_order_ack_token
        ├── Clears tg_conf & tg_hva on any cart/profile/address mutation
        ├── Proxies SSE streams zero-buffer (/chat/stream, /orders/{id}/events)
        └── Forwards strictly server-authoritative dish_id/quantity payloads
              ▼
FastAPI + Authenticated /mcp (port 8000) ──► PostgreSQL
```


---

## Phase 6 Architecture Additions

- **Agent Request Mode Routing:** `backend/app/agent/constraints.py::classify_request_mode` injects `request_mode` (`order` vs `browse`) into `TRUSTED SERVER CONTEXT` without altering backend policy gates or requiring hardcoded sample intents.
- **Voice Pipeline (`backend/app/api/voice.py`):** In-memory multipart proxy to Groq `whisper-large-v3-turbo`; zero audio storage; browser BFF enforces CSRF + Origin checks and inserts editable text into the composer without auto-sending.
- **Group Ordering Subsystem (`backend/app/services/group_service.py`, `backend/app/api/groups.py`):** Migration `d4a9b2c1e604` adds `group_sessions`, `group_participants`, `group_cart_items`, and `group_events`. Invite tokens (`grp_*`, 32-byte CSPRNG) are stored strictly as SHA-256 hashes. Checkout locks the group, revalidates every contribution against combined host+participant diet/allergens, syncs into the host's cart, and delegates to the existing atomic `order_service.preview_order` / `place_order` protocol.
- **Contextual Recommendations (`backend/app/services/context_service.py`):** Process-local 10m TTL cache around Open-Meteo (coarse city centroids only) combined with `ZoneInfo` meal-slot resolution and overnight opening-hours parsing, routed strictly through `catalog_service.search_restaurants(open_only=True)`.
- **Frontend Routes (55 total):** Added `/groups`, `/groups/[id]`, `/groups/join/[token]`, `ContextCard.tsx`, `VoiceControls.tsx`, and 17 same-origin BFF routes under `/api/bff/{voice,context,groups,me/personalization}/**`.
