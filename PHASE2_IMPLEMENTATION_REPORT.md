# PHASE2_IMPLEMENTATION_REPORT.md — Twiggy Genie Phase 2 Report

> **Base Commit:** `6719d3a` (Phase 1 Foundation)
> **Status:** **Phase 2 Complete — Awaiting Explicit Approval Before Phase 3 (`/mcp`)**
> **Verification Environment:** Python `3.14.11` (`backend/.venv`), real isolated PostgreSQL `18.6` (`127.0.0.1:5433`). Docker daemon was offline on this host; `docker-compose.yml` and `backend/Dockerfile` target **PostgreSQL 16 + Python 3.12** (unexecuted on this host — clearly noted in §7).

---

## 1. Files Created & Modified

### New Files
- `migrations/versions/b2e4c7f19a02_phase2_commerce_enhancements.py` — Clean incremental migration renaming `order_status` enum `'confirmed'` → `'accepted'`, adding server-bound authz columns (`effective_budget_paise`, `policy_hash`, `requires_budget_override`, `budget_override_authorized_at`, `budget_override_amount_paise`, `big_order_ack_token_hash`), persisted lifecycle timestamps & restart-safe `next_transition_at`, and `UNIQUE(order_id, status)` on `order_events`.
- `backend/app/core/errors.py` — Canonical `ErrorCode` enum & `CommerceError` structured payload.
- `backend/app/schemas/commerce.py` — Strict Pydantic v2 DTOs shared between Phase 2 REST and Phase 3 MCP.
- `backend/app/services/eta.py` — Haversine great-circle distance, road factor `1.30x`, simulated `20.0 km/h` courier speed, min `5 min` buffer, ceiling rounding, parallel `max(prep_minutes)` aggregation.
- `backend/app/services/policy_engine.py` — Pure centralized deterministic safety engine (zero HTTP/LLM imports), diet narrowing, **enforced** supplementary allergen metadata, untrusted vendor description wrapper, integer-paise math (zero invented delivery fee/GST), canonical `cart_hash` & `policy_hash`.
- `backend/app/services/catalog_service.py` — Dish-level `search_restaurants` (independent of restaurant names/cuisine labels) & `get_menu`.
- `backend/app/services/cart_service.py` — Owner-scoped versioned cart (`add`, `view`, `update`, `remove`, `clear`, atomic `substitute_cart_item`), automatic confirmation invalidation.
- `backend/app/services/order_service.py` — `preview_order`, `authorize_budget_override`, `acknowledge_high_value`, atomic `place_order`, `track_order`, `list_orders`, `cancel_order`, `advance_order_status`, restart-safe `process_due_order_transitions` (`FOR UPDATE SKIP LOCKED`).
- `backend/app/api/commerce.py` — REST commerce routes + authenticated SSE `/api/orders/{id}/events` (`Last-Event-ID` replay, heartbeats, duplicate suppression, disconnect handling).
- `tests/test_eta_and_catalog.py`, `tests/test_commerce_guardrails.py`, `tests/test_concurrency_and_lifecycle.py` — 16 new real-PostgreSQL tests (40 total).

### Modified Files
- `backend/app/core/config.py`, `backend/app/models/entities.py`, `backend/app/main.py` (CommerceError handler + simulator lifespan task with warning log).
- `README.md`, `ARCHITECTURE.md`, `MCP_CONTRACT.md`, `THREAT_MODEL.md`.

---

## 2. Actual Test Results (Real PostgreSQL)

Command: `pytest -v --tb=short` (in `backend/`, against `twiggy_genie_test` PostgreSQL `18.6`):
- **Result:** **40 passed, 0 failed, 0 errors** in **`20.32s`** (`pytest 9.2.0`, `pytest-asyncio 1.5.0`).
- Covers all 24 Phase 1 tests **plus** 16 Phase 2 tests:
  - `test_eta_and_catalog.py` (4/4): zero distance, invalid coords (`NaN`/`Inf`/`91°`/`181°`), exact ceiling boundaries, multi-item `max(prep_minutes)`, dish-level search independent of cuisine/name, diet narrowing (never widening), enforced supplementary allergens (`fish` → `Fish Fry`, `gluten` → `Bhel Puri`), all 8 poisoned descriptions wrapped as `UNTRUSTED_VENDOR_TEXT`.
  - `test_commerce_guardrails.py` (6/6): all 9 closed restaurants blocked, diet bypasses (`jain`/`veg`/`eggetarian`), supplementary allergen bypasses, invalid quantities (`0`, `-2`, `51`, `999`), failed substitution preserving cart & version, explicit one-time budget override leaving saved `user_profiles.budget_paise` unchanged, exact `₹2,000` (`200_000` paise) vs `>₹2,000` server-minted `big_order_ack_token` (spoofed token rejected), cross-user theft, cart edit / address edit / profile edit / expiry / mid-checkout restaurant closure / authoritative price change / replay rejection.
  - `test_concurrency_and_lifecycle.py` (6/6): **10-way concurrent `place_order`** (1× `201`, 9× `409`, exactly 1 order in DB), concurrent cart-edit vs checkout TOCTOU, concurrent profile-update vs checkout TOCTOU, concurrent restaurant-closure vs checkout TOCTOU, full `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` restart-safe progression + illegal transition rejection + duplicate-event DB prevention + cancel cutoff + cross-user SSE 404 + `Last-Event-ID` replay, pre-cutoff cancellation & double-cancel rejection.

---

## 3. Live HTTP Smoke Test & Before/After State Evidence

Executed live against Uvicorn (`127.0.0.1:8000`) + PostgreSQL (`127.0.0.1:5433`):
```text
GET /health/ready -> 200 {'status': 'ready', 'service': 'Twiggy Genie', 'version': '0.1.0', 'database': 'ok'}
GET /api/restaurants -> 200 matches=2 first=R001 eta=42m
GET /api/restaurants/R001/menu -> 200 safe=18 excluded=7
CART_BEFORE_ADD -> ver=1 items=[] total_paise=0
CART_AFTER_ADD -> ver=2 items=[('D0001', 1)] total_paise=34300 eta=42m
PREVIEW -> conf_prefix=conf_jRFzyCuSx ver=2 total_paise=34300 budget_ok=True big_order=False
ORDER_PLACED -> 201 num=TWG-20261221-15314E status=placed total_paise=34300 sse=/api/orders/7d240d15-9dcf-4b76-952e-530dfd7a8b98/events
CART_AFTER_PLACE -> ver=3 items=[] total_paise=0
REPLAY_BLOCKED -> 409 code=CONFIRMATION_ALREADY_USED
SSE_STREAM -> 200 ct=text/event-stream; charset=utf-8 events=1
ORDER_CANCELLED -> 200 status=cancelled cancellable=False
```
Dev database verified clean afterwards: `(restaurants=120, dishes=3000, orders=0)`.

---

## 4. Concurrency & Race-Condition Findings
- **Real bug discovered & fixed during Phase 2 testing:** `advance_order_status` and `cancel_order` raised `CommerceError` after acquiring `FOR UPDATE` without explicitly calling `await db.rollback()`. Inside FastAPI requests the session closes automatically, *but* direct pure-service callers (like tests or future Phase 3 MCP handlers sharing a session) could hold an uncommitted row lock. Fixed cleanly by calling `await db.rollback()` before raising on domain rejections.
- **10-way concurrent `place_order`:** Strictly **1 winner (`201`)**, **9 rejections (`409`)**, **1 row in `orders`**, backed by canonical 7-table lock order + atomic `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(orders.confirmation_id)`.
- **TOCTOU races (cart edit, profile update, restaurant closure):** Zero inconsistent orders created.

---

## 5. Static Analysis, Format, Dependency & Secret Scans
- `ruff check backend/app tests scripts` → **All checks passed!**
- `ruff format --check backend/app tests scripts` → **37 files already formatted**
- `pip-audit --skip-editable` → **No known vulnerabilities found**
- Static secret scan (`test_no_hardcoded_secrets_in_source_files`) → **PASSED** (0 hardcoded API keys / private keys)
- Migration `alembic -c alembic.ini upgrade head` → `b2e4c7f19a02 (head)` clean

---

## 6. Security Findings & Controls Verified
1. **Supplementary allergen metadata is now enforced, not advisory:** `Fish Fry` (93 rows) is blocked for `fish`-allergic users; `Bhel Puri` (64 rows) is blocked for `gluten`-allergic users — raw dataset `dishes.allergens` untouched.
2. **Server-validated `>₹2,000` & budget-override flows:** No client boolean bypasses. Over-₹2,000 orders require a server-minted `hva_...` token from `/api/orders/acknowledge-high-value` (SHA-256 hashed in DB, constant-time verified). Budget overrides authorize strictly one confirmation without modifying `user_profiles.budget_paise`.
3. **Closed venues (all 9) & injected descriptions (all 8):** Verified blocked/tagged consistently.
4. **Cross-user isolation:** Cart, confirmation, order, cancel, and SSE endpoints return uniform `404` for foreign owners.

---

## 7. Known Limitations & Remaining Deployment Blockers
1. **Docker / Postgres 16 / Python 3.12 container build unexecuted locally:** Docker Desktop daemon is offline on this Windows host, and Windows Application Control blocks `uv`'s CPython 3.12 shim (`os error 4551`). Live tests ran on Python `3.14.11` + PostgreSQL `18.6`. **Blocker before final submission:** Run `docker compose up --build` and CI on a Docker-enabled Linux runner to prove container parity.
2. **Simulated order tracking & ETA:** Explicitly disclosed via `tracking_simulated: true` in order responses and event payloads.
3. **In-memory rate limiter:** Process-local; fine for single instance, swap to Redis for multi-worker production scaling.
4. **Phase 3 MCP server (`/mcp`) and Phase 4 Genie agent** are not yet implemented (deliberately awaiting approval).

---

## 8. Next Step
Ready for **Phase 3 — Authenticated Remote MCP Server (`/mcp`, Streamable HTTP)** exposing all 8 typed tools directly over these pure commerce services (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`). Reply **"Approved — proceed to Phase 3"** when ready.
