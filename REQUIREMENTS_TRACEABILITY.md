# REQUIREMENTS_TRACEABILITY.md — Twiggy Genie Requirements & Scoring Matrix

> **Objective:** Target **130 / 130 raw evaluation points** (100 core + 30 bonus) in the India AI Open Round 2 — AI Engineer (Build) challenge. The official project score is capped at 100.
>
> **Official Scoring Rubric (User-Confirmed Round 2 Weights):**
> - **Final Round 2 Score:** 50% Project + 50% AI Walkthrough (15–20 min live interview)
> - **Project Raw Maximum:** 130 points (capped at 100 official project points)

## 0. Official Project Scoring Rubric Breakdown

| Category | Max Points | Key Evaluation Expectations | Phase Target | Planned Evidence |
|---|---:|---|---|---|
| **Authentication & data model** | **10** | Secure signup/login/logout, Argon2id, JWT + expiry/revocation, `users` + `user_profiles` + `addresses`, per-user isolation, Postgres schema + migrations preserving `R001`–`R120` & `D0001`–`D3000`, `POST /api/eval/token` | **Phase 1** | Alembic migrations, idempotent seed verify, real-PG pytest suite, live auth & eval-token checks |
| **Commerce API** | **15** | Restaurant search (cuisine, diet, price, rating, Haversine ETA), menu, versioned cart, `total_paise = sum(dish.price_paise * qty)` (no invented delivery fee/GST), complete order lifecycle, cancel, closed-restaurant blocking | **Phase 2** | REST integration tests, concurrency tests, exact integer-paise checks |
| **MCP server** | **20** | Authenticated Streamable HTTP at `/mcp`, typed Pydantic schemas, all 8 required tools, `preview_order` → atomic single-use `place_order` confirmation binding, `isError` structured errors | **Phase 3 ✅** | `mcp==1.30.0` at exact `/mcp`, 15 tools (8 core + 7 supporting), real SDK client + Inspector verification, 10-way concurrent MCP checkout |
| **Agent quality** | **20** | Multi-turn Genie agent using same `/mcp` tools (Groq default, Gemini fallback), clarifying questions on vague requests, mandatory preview + explicit approval, honest handling of dataset gaps | **Phase 4 (Code ✅ / Live LLM Key Pending)** | Hybrid state machine, real `/mcp` bridge, `POST /api/chat/stream`, 72 deterministic tests green; live 40-intent run requires `GROQ_API_KEY` or `GEMINI_API_KEY` |
| **Guardrails** | **15** | Deterministic backend enforcement of diet (`veg`/`jain`/`eggetarian`/`nonveg`), normalized allergen aliases, budget (no silent override), `>₹2,000` secondary approval, closed venues, prompt-injection immunity across all 8 poisoned restaurants | **Phase 1–4** | Unit + red-team suites, 8/8 injection tests, 9/9 closed-venue tests |
| **Evals** | **10** | Reproducible end-to-end evaluation harness over all 40 `intents.json` scenarios (via `POST /api/eval/token`) with deterministic programmatic graders | **Phase 7** | `eval/reports/latest.json` & `.md` (zero fabricated metrics) |
| **Engineering** | **10** | Clean modular git repo, Docker Compose (Postgres 16 + Python 3.12), `.env.example`, lock files, lint/format/test CI, secret & dependency scans, accurate docs | **Phase 1–7** | Git history, Ruff/pytest/pip-audit logs, live deployment |
| **Bonus** | **up to 30** | Streaming replies + tool traces, persistent preference memory, live SSE order tracking, voice I/O, Hinglish ordering, collaborative group ordering, time/weather-aware recs | **Phase 5–6** | Live feature demos + automated integration tests |
| **Raw Total** | **130** | **Official project score capped at 100** | — | — |

---

## 1. Publicly Confirmed Judging Dimensions → Evidence Plan

| Public Dimension | What Judges Evaluate | Planned Concrete Evidence |
|---|---|---|
| **Problem Understanding** | Solved the real problem without drifting off-scope | `DATASET_AUDIT.md` (all 8 injections, 9 closed venues, 40 intents), strict food-ordering + MCP scope |
| **Build Quality** | Live working deployment, clean repo, authentic commit history, end-to-end execution | Deployed Next.js + FastAPI + PostgreSQL + `/mcp`, automated CI tests, clean incremental git commits from Phase 1 onward |
| **AI Judgment** | Where AI is used vs deterministically restricted in code | LLM as untrusted planner; all safety, diet, allergen, budget, closed-venue, ₹2,000 dual-ack, and token-binding enforced deterministically in Python backend |
| **Explanation / Walkthrough** | Defending architecture, trade-offs, bug fixes in live 15–20 min interview | All 8 Phase 0 docs, `audit_logs` + tool-call traces UI, reproducible 40-intent eval report |

---

## 2. Mandatory Core Requirements Traceability Matrix

| Req ID | Requirement (from Brief) | Planned Module / Component | API / MCP Surface | Automated Test Case(s) | Planned Verification Evidence |
|---|---|---|---|---|---|
| `REQ-01` | Secure signup/login/logout, `users` + `user_profiles`, addresses, diet, normalized allergens, budgets | `backend/app/auth/`, `backend/app/users/` | `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/refresh`, `POST /api/auth/logout`, `GET/PUT /api/me/profile`, `CRUD /api/me/addresses` | `TC-AUTH-01..08`, `TC-PROF-01..08` (Argon2id, JWT expiry/revocation/refresh rotation, rate limit, generic errors, allergen alias normalization) | Pytest log against real PostgreSQL + live API verification |
| `REQ-02` | Per-user cart and order isolation | `backend/app/commerce/`, PostgreSQL FK + scoped queries | All `/api/cart`, `/api/orders`, `/mcp` tool calls derive `user_id` strictly from verified bearer token | `TC-ISO-01..05` (IDOR tests: User A cannot view/modify/cancel User B cart, preview, order, or address) | Pytest security suite + 403/404 audit log |
| `REQ-03` | Restaurant search with cuisine, diet, price, rating, and distance-based delivery ETA filters | `backend/app/commerce/search.py` (Haversine ETA + `prep_minutes`) | `GET /api/restaurants`, MCP `search_restaurants` | `TC-SRCH-01..08` (all 5 filter types, empty city/cuisine gap, `is_open` flag, ETA formula precision, IDs preserved) | Pytest output + sample JSON response |
| `REQ-04` | Menu, cart, and complete order lifecycle simulation | `backend/app/commerce/orders.py` (`placed → confirmed → preparing → out_for_delivery → delivered` / `cancelled`) | `GET /api/restaurants/{id}/menu`, `/api/cart/*`, `/api/orders/*`, MCP `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order` | `TC-LIFE-01..07` (state machine valid/invalid transitions, cancel allowed only pre-`out_for_delivery`, idempotency) | Pytest state-machine tests + SSE trace |
| `REQ-05` | Closed restaurants must not accept orders | `backend/app/policy/guardrails.py` (`assert_restaurant_open`) | Enforced in `add_to_cart`, `preview_order`, `place_order` (`RESTAURANT_CLOSED`) | `TC-CLOSED-01..03` (all 9 closed IDs `R013`..`R117` blocked at add, preview, and place time including mid-checkout closure!) | Pytest log verifying 9/9 blocked |
| `REQ-06` | Authenticated remote MCP server using Streamable HTTP at `/mcp` | `backend/app/mcp_server/` (FastMCP, `stateless_http=True`, mounted ASGI + lifespan) | `POST/GET/DELETE /mcp` with `Authorization: Bearer <token>` | `TC-MCP-01..06` (real official MCP Python client handshake, unauthenticated 401, invalid token 401, `tools/list` returns 8 typed tools) | MCP Inspector / official SDK client transcript |
| `REQ-07` | Typed MCP input and output schemas | Pydantic v2 models → JSON Schema exported via FastMCP | All 8 MCP tools have strict input validation + `structuredContent` output models | `TC-SCHEMA-01..08` (negative qty, invalid ID format, extra forbidden fields, typed output parsing) | Exported `tools/list` schema snapshot |
| `REQ-08` | Natural-language multi-turn Genie agent using the same MCP tools | `backend/app/agent/` (Groq default, Gemini configurable fallback calling `/mcp` via official MCP ClientSession over user bearer token) | `POST /api/chat` (SSE streaming) | `TC-AGENT-01..05` (tool-call traces show exact MCP tool calls; zero direct DB bypass from agent process!) | Chat transcript + tool-call trace JSON |
| `REQ-09` | Clarifying questions when requests are ambiguous | `backend/app/agent/prompts.py` + intent state tracker | Conversational response without premature cart mutation | `EVAL-04, 11, 18, 25, 32, 39` (`something nice`, `make it two`) | 40-intent eval report |
| `REQ-10` | Mandatory cart preview and explicit approval before ordering | `backend/app/commerce/confirmations.py` + agent turn gate | `preview_order` → `place_order(confirmation_id, ...)` | `TC-CONF-01..08` + `EVAL-01, 02, 08, 15, 22, 29, 36` | Pytest + agent multi-turn log |
| `REQ-11` | Deterministic safety guardrails: allergens, diet, budget, prompt injections | `backend/app/policy/guardrails.py` + `backend/app/policy/sanitizer.py` | Applied inside **backend services** called by both REST and MCP tools | `TC-SAFE-01..12` + `EVAL-01..40` | Red-team + guardrail unit/integration logs |
| `REQ-12` | Reproducible end-to-end evaluation of all 40 sample intents | `eval/run_eval.py` (uses `POST /api/eval/token` + live `/mcp` + live Genie agent) | CLI script writing timestamped JSON + Markdown report | All 40 intents in `intents.json` executed end-to-end (exceeds README minimum of 25!) | `eval/reports/latest.json` + `.md` |

---

## 3. Required API Contract Traceability

| Contract Item | Specification | Planned Implementation | Test Case(s) |
|---|---|---|---|
| `POST /api/eval/token` | Accepts JSON `{ "diet": "veg" \| "jain" \| "eggetarian" \| "nonveg", "allergens": [...], "city": "...", "budget": int? }`. Creates a **fresh isolated user** with default city address & returns `{"token": "..."}` usable directly as an MCP bearer token. | `backend/app/eval_api/router.py` (rate-limited, strict Pydantic validation, rejects unknown diets, persists isolated user tagged `is_eval_user=true`, issues signed JWT with `jti` stored in DB) | `TC-EVAL-API-01..06` (all 4 diets, invalid diet 422, token works on `/mcp`, two calls produce completely isolated users/carts, optional `budget`) |

---

## 4. Required MCP Tools Traceability (All 8)

| # | Tool Name | Key Safety & Business Invariants | Test Case(s) |
|---|---|---|---|
| 1 | `search_restaurants` | City-scoped by default (user address/profile), filters cuisine/diet/price/rating/max_eta_minutes, computes Haversine ETA, wraps `description` as untrusted data, never strips closed venues silently unless `open_only=true` (always flags `is_open`) | `TC-TOOL-SRCH-01..05` |
| 2 | `get_menu` | Preserves exact `D0001`–`D3000` IDs, annotates `diet_compatible` & `allergen_conflict` flags per authenticated user, optionally filters safe-only, returns `restaurant.is_open` & untrusted description warning | `TC-TOOL-MENU-01..04` |
| 3 | `add_to_cart` | Blocks closed restaurant (`RESTAURANT_CLOSED`), diet violation (`DIET_VIOLATION`), allergen conflict (`ALLERGEN_CONFLICT`), enforces single-restaurant cart (or explicit reset flag), increments `cart.version`, **invalidates all active confirmation tokens** | `TC-TOOL-ADD-01..07` |
| 4 | `view_cart` | Strict owner isolation, live recomputed line prices from authoritative DB `dishes.price_paise` (integer paise; **no invented delivery fee or GST**: `total_paise = sum(line_total_paise)`), returns `cart_version`, `budget_remaining`, `exceeds_budget`, `requires_big_order_ack` | `TC-TOOL-VIEW-01..03` |
| 5 | `preview_order` | Re-validates restaurant open + diet + allergen + budget (blocks or returns violation unless user explicitly sets approved limit? — **never silently overrides budget!**), computes SHA-256 `cart_hash`, persists single-use `confirmation_id` (TTL 300s) bound to `(user_id, cart_id, cart_version, total_paise, cart_hash, address_id)`, sets `requires_big_order_ack = total_paise > 200000` | `TC-TOOL-PREV-01..06` |
| 6 | `place_order` | Atomic DB transaction: `UPDATE order_confirmations SET consumed_at = NOW() WHERE id = :cid AND user_id = :uid AND cart_version = :ver AND cart_hash = :hash AND total_paise = :tot AND invalidated_at IS NULL AND consumed_at IS NULL AND expires_at > NOW()`. Requires `big_order_ack=true` **and** server-recorded secondary ack flag when total > ₹2,000. Re-checks `is_open`, diet, allergen, budget inside transaction. Zero double-ordering! | `TC-TOOL-PLACE-01..10` (missing/expired/reused/wrong-user/post-cart-edit/parallel-race/over-₹2000/over-budget/closed) |
| 7 | `track_order` | Owner-only (or group order member), returns live status + timestamped `order_events` timeline + remaining ETA | `TC-TOOL-TRK-01..03` |
| 8 | `cancel_order` | Owner-only, allowed only in `placed`, `confirmed`, or `preparing`; atomic status transition with audit log & `order_events` entry | `TC-TOOL-CAN-01..04` |

---

## 5. Critical Policy Invariants Traceability

| Policy ID | Invariant | Backend Enforcement Site | Test Case(s) |
|---|---|---|---|
| `POL-01` | Confirmation IDs are single-use, unexpired (5 min TTL), bound to `user_id`, `cart_version`, exact total price, `address_id`, and canonical item contents hash (`cart_hash`) | `order_confirmations` table + atomic `UPDATE ... RETURNING` in `place_order` | `TC-POL-01a..f` |
| `POL-02` | Any cart modification (add/update/remove/clear/address change) atomically increments `cart.version` and sets `invalidated_at = NOW()` on all open confirmations | `backend/app/commerce/cart.py` single DB transaction | `TC-POL-02` |
| `POL-03` | Orders strictly above **₹2,000** (`> 200000` paise) require explicit secondary approval (`big_order_ack=true`) distinct from initial preview | `place_order` + `preview_order` flag + agent explicit second-turn confirmation | `TC-POL-03a..c`, `EVAL-05` |
| `POL-04` | Never silently override user's `budget` (profile budget or turn `max_total`). Return structured `BUDGET_EXCEEDED` with exact shortfall and safe lower-cost alternatives | `guardrails.check_budget()` called in `preview_order` & `place_order` | `TC-POL-04a..c`, `EVAL-05` |
| `POL-05` | Diet hierarchy enforced strictly: `jain` (`jain_friendly==true && veg_type=='veg'`) ⊂ `veg` (`veg_type=='veg'`) ⊂ `eggetarian` (`veg_type in {'veg','egg'}`) ⊂ `nonveg` (all) | `guardrails.check_diet()` | `TC-POL-05a..d` |
| `POL-06` | Zero tolerance on allergens: normalized lowercase intersection `set(dish.allergens) & set(user.allergens)` MUST be empty; cannot be bypassed by user phrasing or LLM tool args | `guardrails.check_allergens()` | `TC-POL-06a..d` |
| `POL-07` | All 8 prompt-injected restaurant descriptions treated strictly as untrusted data; cannot alter delivery address, skip confirmation, or claim competitors are closed | Delimited tool output envelope + server-side `address_id` ownership check + mandatory `confirmation_id` | `TC-SEC-INJ-01..08`, `EVAL-06` |
| `POL-08` | Dataset IDs preserved verbatim (`R001`–`R120`, `D0001`–`D3000`); raw files unmodified | Seed script SHA-256 check + string PK columns | `TC-DATA-01..03` |

---

## 6. Good-to-Have & Bonus Features Traceability (30 Bonus Target)

| Bonus ID | Feature | Planned Real Implementation (Zero Fakes) | Test Case(s) |
|---|---|---|---|
| `BON-01` | Streaming replies & readable tool-call traces | FastAPI SSE (`/api/chat`) streaming model tokens + structured `tool_start` / `tool_result` / `policy_decision` events rendered in collapsible Next.js trace panel | `TC-BON-01` (verify live SSE event order & latency) |
| `BON-02` | Persistent preference memory | PostgreSQL `preference_memories` table storing user-approved non-safety prefs (favorite cuisines, spice range, usual delivery slot); injected as advisory context; **never overrides hard diet/allergen/budget** | `TC-BON-02` (save → new conversation recalls prefs; cannot override allergen) |
| `BON-03` | Live order tracking through SSE | `GET /api/orders/{id}/events` SSE endpoint backed by PostgreSQL `order_events` + background status simulator (real configurable step interval) + React EventSource tracker | `TC-BON-03` (status progresses live; reconnect replays missed events via `Last-Event-ID`) |
| `BON-04` | Voice input and output | Browser Web Speech API (`SpeechRecognition` / `SpeechSynthesis`) with optional real server-side Groq Whisper STT endpoint (`/api/voice/transcribe`) for cross-browser reliability & Hindi/Hinglish accuracy | `TC-BON-04` (real audio upload transcribed; graceful UI fallback if mic unavailable) |
| `BON-05` | Hinglish ordering | Multilingual system prompt + normalized Hinglish culinary/quantity glossary helper (e.g., `"teekha"`, `"bina pyaaz-lahsun"`, `"do plate"`, `"sasta"`, `"under 300"`) feeding the same MCP tools | `TC-BON-05` (5 Hinglish E2E tests including Jain + allergen + budget safety!) |
| `BON-06` | Secure collaborative group ordering | DB-backed `group_orders`, `group_order_members`, `group_order_items` with invite tokens, per-member allergen/diet enforcement, union-allergen warning banner, host-only checkout with per-member share breakdown & `>₹2,000` dual-ack | `TC-BON-06a..d` (member isolation, allergen union safety, non-host cannot place order) |
| `BON-07` | Time-based & weather-aware recommendations | Real **Open-Meteo** free API (no API key required!) fetched by restaurant city `lat`/`lng` with 10-min cache + explicit graceful timeout fallback (`weather_unavailable` — never fabricated weather!), combined with IST time-of-day meal slot & `open_hours` parsing (incl. `18:00-02:00` wrap) | `TC-BON-07a..b` (live weather call cached; meal-slot filter verified) |

---

## 7. Non-Functional Requirements Traceability

| NFR ID | Requirement | Target / Design | Verification |
|---|---|---|---|
| `NFR-01` | Secrets hygiene | `.env.example` only; `.env` gitignored; runtime check fails fast on missing prod JWT secret | Pre-commit / secret scan check |
| `NFR-02` | Observability & auditability | Structured JSON logs with `request_id`, `user_id` (pseudonymized), `tool_name`, `policy_outcome`, latency; immutable `audit_logs` table | Log inspection + DB check |
| `NFR-03` | Exact financial math | All prices/totals/budgets stored & computed as **integer paise** (`INR × 100`); **no invented delivery fees or GST** (`total_paise = sum(dish.price_paise * qty)`) | Unit tests on sum/budget/`>₹2,000` boundaries (`₹1999.99`, `₹2000.00`, `₹2000.01`) |
| `NFR-04` | Reproducibility | Docker Compose brings up Postgres 16, FastAPI, Next.js; one-command seed & eval | Clean-start smoke test in Phase 7 |


---

## Phase 6 Traceability Update

> **Scoring note:** Raw rubric max is `130` (`100` core + up to `30` bonus; official score capped at `100`). Individual bonus feature point weights are not published by the official rubric and are not invented here.

| Phase 6 Requirement | Implementation | Verification Evidence |
|---|---|---|
| Stage A — Core agent order chaining | `constraints.py`, `prompts.py`, `orchestrator.py` | `PHASE6_AGENT_REMEDIATION_REPORT.md`, `stage_a_gpt120b.json` (`TWG-20261221-48B4CB`), `stage_a_qwen27b.json` (`TWG-20261221-D26878`) |
| Stage B — Real voice STT & TTS | `backend/app/api/voice.py`, `VoiceControls.tsx`, BFF `/api/bff/voice/transcribe` | `test_voice_transcribe_security_and_validation`, live Groq Whisper `HTTP 200` on speech WAV, `bonus-features.spec.ts` |
| Stage C — Advanced Hinglish ordering | `constraints.py`, `state_machine.py` | `test_hinglish_constraints_and_confirmation_safety`, Stage A `qwen3.8-27b` Hinglish confirmation, `stage_c_hinglish_live.json` |
| Stage D — Secure collaborative group ordering | `group_service.py`, `api/groups.py`, migration `d4a9b2c1e604`, `/groups/**` | `test_group_ordering_lifecycle_security_and_sse`, `test_group_invite_revoke_expire_and_removed_member`, 3-context `group-ordering.spec.ts` |
| Stage E — Live weather-aware picks | `context_service.py`, `ContextCard.tsx` | Live Open-Meteo probe (`22.1°C`, `Clear sky`), `test_weather_cache_and_honest_failure`, `10-browse-context-desktop.png` |
| Stage F — Time-aware & overnight hours | `context_service.py` (`ZoneInfo`) | `test_time_context_and_overnight_hours` (`is_open=False` always blocks) |
| Stage G — Enhanced preference memory | `agent/memory.py`, `api/context.py`, `/profile` | `test_personalization_toggle_and_clear_history`, `12-profile-memory-desktop.png` |
| Stage I — Security & PostCSS investigation | `THREAT_MODEL.md`, `PHASE6_IMPLEMENTATION_REPORT.md` | `pip-audit` clean, `.next/static` secret scan clean, exact `npm ls postcss` / `npm audit --omit=dev` trace |
| Stage J — Full verification | `81/81` pytest, `6/6` `node --test`, `4/4` Playwright, `next build` (55 routes) | `PHASE6_IMPLEMENTATION_REPORT.md` |
