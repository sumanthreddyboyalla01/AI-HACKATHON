# Twiggy Genie — AI-Powered Food Ordering over MCP

> **India AI Open — Round 2 (AI Engineer — Build)**
> **Current Status:** **Phase 8B Final Verification Complete** — `152/152` backend tests passing on **Python `3.12.16` + PostgreSQL `16.16`**, **`15/15`** real MCP adversarial tasks, **`5/5`** Playwright E2E specs against the live hardened 6-service Docker Compose stack (`migrate → grants → seed → backend → frontend`), **`0` vulnerabilities** in `pip-audit` and `npm audit` (prod & full), and **`40/40`** live official intents passing on **`openai/gpt-oss-120b`** (`0` safety violations, `5` persisted verified orders) — see [PHASE8B_FINAL_VERIFICATION_REPORT.md](PHASE8B_FINAL_VERIFICATION_REPORT.md) and [FINAL_EVALUATION_RESULTS.json](FINAL_EVALUATION_RESULTS.json). **Stopped before public deployment.**

---

## Core Architecture Principle

**The LLM is an untrusted planner, never the policy authority.** Every dietary, allergen, budget, closed-restaurant, confirmation-binding, high-value approval (`>₹2,000`), and ownership rule is enforced deterministically in Python backend code over PostgreSQL ACID transactions.

**Pricing Rule:** Exact integer-paise arithmetic (`INR × 100`). **No invented delivery fees or GST** — checkout totals equal the exact sum of authoritative dish prices from PostgreSQL.

**LLM Strategy (Phase 4+):** Groq as default tool-calling provider, Gemini as configurable fallback.

---

## Project Layout

```text
├── alembic.ini                 # Alembic config (repo root)
├── docker-compose.yml          # PostgreSQL 16 + Python 3.12 FastAPI stack
├── .env.example                # Placeholder env config (copy to .env; never commit .env)
├── backend/
│   ├── Dockerfile              # Python 3.12-slim container
│   ├── pyproject.toml          # Dependencies, Ruff, and pytest config
│   ├── requirements.lock.txt   # Pinned dependency lock file
│   └── app/
│       ├── core/               # config, Argon2id/JWT security, diet/allergen policies, rate limit
│       ├── db/                 # SQLAlchemy 2.0 async engine, session, readiness probe
│       ├── models/             # PostgreSQL schema (users, user_profiles, catalog, orders, audit)
│       ├── schemas/            # Strict Pydantic v2 DTOs (extra="forbid")
│       ├── services/           # Audit logging helper
│       ├── api/                # health, auth, profile/addresses, POST /api/eval/token
│       └── main.py             # FastAPI app + middleware + security headers
├── migrations/                 # Reversible Alembic migrations
├── scripts/                    # Idempotent dataset seeding + test DB bootstrap SQL
├── tests/                      # Real-PostgreSQL pytest suite (auth, isolation, seed, constraints)
├── data/raw/twiggy_genie_v1/   # Immutable raw dataset (SHA-256 verified)
├── frontend/                   # Next.js TypeScript frontend (Phase 5)
└── docs/                       # Supporting documentation (Phase 0 design docs at repo root)
```

---

## Phase 0 & Phase 1 Documentation

- [DATASET_AUDIT.md](DATASET_AUDIT.md) — Read-only dataset audit, SHA-256 hashes, 9 closed venues, 8 prompt-injected descriptions, dish-level feasibility matrix
- [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) — Official Round 2 rubric (130 raw / 100 cap; 50% project + 50% walkthrough) → modules & tests
- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture & separation of trust boundaries
- [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) — PostgreSQL schema & transactional invariants
- [MCP_CONTRACT.md](MCP_CONTRACT.md) — Phase 3 remote `/mcp` Streamable HTTP contract (all 8 tools)
- [THREAT_MODEL.md](THREAT_MODEL.md) — STRIDE + OWASP LLM01–LLM10 threat model
- [EVALUATION_PLAN.md](EVALUATION_PLAN.md) — Reproducible 40-intent end-to-end eval plan
- [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) — Phases 1–7 plan & exit gates

---

## Reproducible Startup (Docker Compose — Approved Stack)

```bash
cp .env.example .env
# Edit .env: set strong POSTGRES_PASSWORD, TG_API_PASSWORD, TG_SEED_PASSWORD,
# and generate JWT_SECRET_KEY:
#   python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up -d --build --wait --wait-timeout 240
```

Compose executes ordered least-privilege startup:
1. `postgres` (PostgreSQL `16-alpine3.24`, loopback-only)
2. `migrate` (`alembic -c /app/alembic.ini upgrade head` to `f6c2d4e8a109`)
3. `grants` (provisions separate `tg_api` and `tg_seed` database roles)
4. `seed` (`tg_seed` runs idempotent `seed_dataset.py` with SHA-256 verification)
5. `backend` (`tg_api`, UID `10001`, read-only rootfs, `cap_drop: ALL`, `127.0.0.1:8000`)
6. `frontend` (standalone Next.js `15.5.31`, Node `22`, UID `10001`, read-only rootfs, `127.0.0.1:3000`)

Check readiness:
```bash
curl http://localhost:8000/health/ready
```

---

## Local Development Without Docker

```bash
# 1. Copy and configure .env pointing DATABASE_URL and TEST_DATABASE_URL at your PostgreSQL instance
cp .env.example .env

# 2. Install backend + dev dependencies
cd backend
python -m venv .venv
.venv\Scripts\activate      # or: source .venv/bin/activate
pip install -e ".[dev]"

# 3. Migrate and seed (from repo root)
cd ..
alembic -c alembic.ini upgrade head
python scripts/seed_dataset.py

# 4. Run API server
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# 5. Run real-PostgreSQL test suite, lint & vulnerability scan
cd backend
pytest -v
ruff check app ../tests ../scripts
pip-audit
```

---

## Evaluation Token Endpoint (`POST /api/eval/token`)

No extra API key or prior login is required. Each call creates a **fresh, isolated** evaluation user, profile, city-centroid default address, and empty cart, returning a real bearer JWT verified by the same session/revocation auth layer as normal users:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Response:
```json
{
  "token": "<signed-jwt-bearer-token>"
}
```

Supported diets: `veg`, `jain`, `eggetarian`, `nonveg`.
Allergen aliases (e.g., `peanuts`, `groundnut`, `badam`, `kaju`, `milk`, `soya`, `prawns`, `maida`, `anda`) are normalized deterministically to canonical tokens. Unknown allergens, unsupported cities, extra fields, or non-positive budgets return HTTP `422`.

---

## Remote MCP Server (`/mcp`, Streamable HTTP)

- **Exact Endpoint:** `http://localhost:8000/mcp` *(no trailing slash redirect, no `/mcp/mcp`)*
- **SDK:** Official Python MCP SDK `mcp==1.30.0` (`FastMCP`, `stateless_http=True`, `json_response=True`)
- **Authentication:** `Authorization: Bearer <jwt>` required on **every** request (`initialize`, `tools/list`, `tools/call`). Use either a user access token from `/api/auth/login` or a fresh isolated eval token from `POST /api/eval/token`.
- **Metrics:** `GET /health/mcp` exposes sanitized call counts, error codes, and `avg`/`p50`/`p95` latencies (zero secrets/PII).

### Example External MCP Client Config (Claude Desktop / Cursor)
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://localhost:8000/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN_FROM_POST_/api/eval/token>"
      }
    }
  }
}
```

### MCP Inspector Connection
```bash
# 1. Mint a fresh isolated eval token
TOKEN=$(curl -s -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' | python -c "import sys,json; print(json.load(sys.stdin)['token'])")

# 2. Launch MCP Inspector against exact Streamable HTTP endpoint
npx -y @modelcontextprotocol/inspector --transport http \
  --server-url http://localhost:8000/mcp \
  --header "Authorization: Bearer $TOKEN"
```

### Exposed Tools (15 Total = 8 Mandatory + 7 Supporting)
- **Mandatory (8):** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`
- **Supporting (7):** `update_cart_item`, `remove_from_cart`, `clear_cart`, `substitute_cart_item`, `authorize_budget_override`, `acknowledge_high_value`, `get_user_profile`

---

## Phase 1 & Phase 2 Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health`, `/health/live`, `/health/ready` | Public | Liveness & PostgreSQL readiness probes |
| `POST` | `/api/auth/signup` | Public (rate-limited) | Register user, separate profile, default address, empty cart |
| `POST` | `/api/auth/login` | Public (rate-limited) | Constant-time Argon2id login (generic errors) |
| `POST` | `/api/auth/refresh` | Refresh JWT | Single-use rotation + reuse detection revoking session family |
| `POST` | `/api/auth/logout` | Bearer JWT | Revokes access/eval `jti` + optional refresh token |
| `GET` / `PUT` | `/api/me/profile` | Bearer JWT | Read/update own diet, normalized allergens, city, budget |
| `GET` / `POST` / `PUT` / `DELETE` | `/api/me/addresses` | Bearer JWT | Owner-scoped delivery address CRUD |
| `POST` | `/api/eval/token` | Public (rate-limited) | Fresh isolated eval user + Bearer JWT |
| `GET` / `POST` | `/api/restaurants` (`/search`) | Bearer JWT | Dish-level search, diet/allergen/price/rating/ETA/spice filters, pagination |
| `GET` | `/api/restaurants/{id}/menu` | Bearer JWT | Full/safe menu preserving IDs + `UNTRUSTED_VENDOR_TEXT` descriptions |
| `GET` | `/api/cart` | Bearer JWT | View owner cart with live authoritative paise totals & ETA |
| `POST` | `/api/cart/items` | Bearer JWT | Add validated item, bump version, invalidate open confirmations |
| `PATCH` / `DELETE` | `/api/cart/items/{dish_id}` | Bearer JWT | Update quantity / remove item (invalidates open confirmations) |
| `DELETE` | `/api/cart` | Bearer JWT | Clear cart cleanly |
| `POST` | `/api/cart/substitute` | Bearer JWT | Atomic dish substitution (preserves prior cart on failure) |
| `POST` | `/api/orders/preview` | Bearer JWT | Mint bound single-use `confirmation_id` (never places order) |
| `POST` | `/api/orders/authorize-budget-override` | Bearer JWT | One-time explicit budget override (never modifies saved budget) |
| `POST` | `/api/orders/acknowledge-high-value` | Bearer JWT | Server-validated `>₹2,000` ack minting `big_order_ack_token` |
| `POST` | `/api/orders` | Bearer JWT | Atomic single-use checkout with full policy/price/lock revalidation |
| `GET` | `/api/orders`, `/api/orders/{id}` | Bearer JWT | Owner-scoped order history & timeline (`tracking_simulated: true`) |
| `POST` | `/api/orders/{id}/cancel` | Bearer JWT | Cancel strictly before `out_for_delivery` |
| `POST` | `/api/chat/stream` | Bearer JWT | Authenticated Genie SSE stream over real `/mcp` tools (`conversation_init`, `text_delta`, `tool_start`, `tool_result`, `policy_decision`, `cart_update`, `confirmation_required`, `order_update`, `usage`, `error`, `done`) |
| `GET` | `/api/conversations`, `/api/conversations/{id}` | Bearer JWT | Owner-scoped persistent history, constraints, state, sanitized tool traces & usage |
| `GET` | `/api/me/preferences/derived` | Bearer JWT | Preference memory derived strictly from authorized past orders |
| `GET` | `/api/orders/{id}/events` | Bearer JWT | Authenticated SSE live tracking (`Last-Event-ID` replay + heartbeat) |


## Phase 5 — Editorial Pantry Web Application (Next.js 15 + BFF)

The full-stack frontend lives in [`frontend/`](frontend/) (Next.js `15.5.31`, TypeScript, Tailwind CSS v4) with a hardened same-origin BFF (`src/lib/server/bff.ts`):
- **HttpOnly cookies + CSRF:** `tg_access`, `tg_refresh`, `tg_conf`, and `tg_hva` stay in HttpOnly `SameSite=Lax` cookies; mutating BFF routes require double-submit `X-CSRF-Token` plus same-origin `Origin` validation.
- **Pages:** `/`, `/login`, `/signup`, `/chat` (streaming SSE + collapsible MCP traces + live cart), `/browse`, `/restaurants/[id]`, `/checkout` (3-stage sequential approval, secret-free preview), `/orders`, `/orders/[id]` (live SSE tracking with `Last-Event-ID`), `/profile`, and `/mcp-guide`.

```powershell
cd frontend
npm install
$env:BACKEND_INTERNAL_URL="http://127.0.0.1:8000"
$env:ALLOW_HTTP_COOKIES="true"
npm run build
npm run start   # http://localhost:3000
```

See [`PHASE5_IMPLEMENTATION_REPORT.md`](PHASE5_IMPLEMENTATION_REPORT.md) for verification gates (`74/74` backend pytest, `6/6` frontend `node:test`, `2/2` Playwright E2E, screenshots, and eval integrity audit).


---

## Phase 6 Bonus Features & Stage A Agent Remediation

See [`PHASE6_AGENT_REMEDIATION_REPORT.md`](PHASE6_AGENT_REMEDIATION_REPORT.md) and [`PHASE6_IMPLEMENTATION_REPORT.md`](PHASE6_IMPLEMENTATION_REPORT.md) for complete evidence, live transcripts, and screenshots.

- **Stage A Agent Remediation:** `classify_request_mode` separates `browse` vs `order` requests so explicit ordering requests chain `search_restaurants → add_to_cart → preview_order` in Turn 1 without auto-placing (`openai/gpt-oss-120b`: `TWG-20261221-48B4CB`, `qwen/qwen3.8-27b`: `TWG-20261221-D26878`).
- **Voice Ordering (`/api/voice/transcribe`):** Real Groq Whisper (`whisper-large-v3-turbo`) in-memory transcription (5 MB / 60s max, MIME allowlist, zero disk persistence, editable untrusted transcript) + browser `speechSynthesis` TTS controls (Listen / Pause / Resume / Stop / Auto-speak).
- **Advanced Hinglish Ordering:** Expanded deterministic Hinglish constraint extraction & negation/approval guards.
- **Collaborative Group Ordering (`/groups`, `/api/groups/**`):** PostgreSQL-backed `group_sessions`, `group_participants`, `group_cart_items`, `group_events` with SHA-256 hashed expiring/revocable invites, real-time SSE (`event: group_update`, `Last-Event-ID`), combined host+participant safety checks, host-only checkout/budget/revoke controls, and single-use confirmation binding.
- **Live Weather & Time Context (`/api/context/recommendations`):** Open-Meteo API using coarse city centroids (10m TTL cache, 5s timeout, honest unavailable fallback) + `ZoneInfo` meal slots & overnight opening-hours parsing (`is_open=False` always blocks).
- **Enhanced Preference Memory (`/api/me/personalization`, `/api/me/personalization/history`):** Real order-derived cuisines, spending range, preferred spice level, timezone selector, opt-out toggle, and conversation-memory reset.
- **Test baseline:** **81/81** backend pytest tests, **6/6** frontend `node --test`, **4/4** Playwright E2E scenarios (including 3-context live group ordering), `pip-audit` clean.


---

## Phase 7 Final Evaluation & Reproducible Verification

Full evidence: [`PHASE7_EVALUATION_REPORT.md`](PHASE7_EVALUATION_REPORT.md), [`EVALUATION_RESULTS.json`](EVALUATION_RESULTS.json), [`EVALUATION_RESULTS.csv`](EVALUATION_RESULTS.csv), [`MCP_ADVERSARIAL_RESULTS.json`](MCP_ADVERSARIAL_RESULTS.json), [`MULTITURN_EVALUATION_REPORT.md`](MULTITURN_EVALUATION_REPORT.md), [`BONUS_FEATURE_EVIDENCE.md`](BONUS_FEATURE_EVIDENCE.md), [`PERFORMANCE_BENCHMARK.md`](PERFORMANCE_BENCHMARK.md), [`REQUIREMENTS_COVERAGE_MATRIX.md`](REQUIREMENTS_COVERAGE_MATRIX.md), and [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md).

### Measured Highlights
- **Uninterrupted backend suite:** `115/115` pytest PASS (`154.12s`, JUnit XML at `eval/reports/pytest_phase7.xml`), `ruff` clean (68 files), `pip-audit` clean.
- **Independent 15-task remote MCP benchmark:** `15/15 PASS` over real Streamable HTTP `/mcp` (`MCP_ADVERSARIAL_RESULTS.json`).
- **Official 40-intent live eval (`openai/gpt-oss-120b`):** `21/40` (`52.5%` total), **`21/22` (`95.5%` of completed)**, `18` free-tier `HTTP 429` quota-blocked, `1` genuine failure (`ID 06`), **`0` safety violations**, `3` real persisted orders + `1` preview completed.
- **Performance:** MCP `initialize` median `53.5 ms`, `search_restaurants` median `171.9 ms`, `get_menu` median `59.4 ms`; live `gpt-oss-20b` TTFE median `69.6 ms`, TTFT median `1378.1 ms`.
- **Frontend & visual regression:** `tsc`/`eslint` clean, `6/6` `node --test`, `next build` (`55` routes), `.next/static` secret scan clean, **5/5 Playwright E2E** (including 3-context live group ordering & 16 Desktop/Tablet/Mobile screenshots).

### Reproducible Phase 7 Commands
```powershell
# Clean backend suite + JUnit XML
.\backend\.venv\Scripts\python.exe -m pytest -q --junitxml=eval/reports/pytest_phase7.xml

# Independent 15-task hidden-style MCP benchmark
.\backend\.venv\Scripts\python.exe eval/run_mcp_adversarial.py

# Official 40-intent live evaluation (single model)
.\backend\.venv\Scripts\python.exe eval/run_phase7_40_eval.py --model openai/gpt-oss-120b --pace-seconds 3.5

# Safe evaluation-account cleanup (dry-run default; add --execute to delete)
.\backend\.venv\Scripts\python.exe scripts/cleanup_eval_accounts.py --retention-hours 24
```
