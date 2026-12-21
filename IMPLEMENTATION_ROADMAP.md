# IMPLEMENTATION_ROADMAP.md — Twiggy Genie Phased Build Plan

> **Phase Gate Rule:** Do **NOT** begin Phase 1 until the user explicitly reviews and approves Phase 0 deliverables (`DATASET_AUDIT.md`, `REQUIREMENTS_TRACEABILITY.md`, `ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `MCP_CONTRACT.md`, `THREAT_MODEL.md`, `EVALUATION_PLAN.md`, `IMPLEMENTATION_ROADMAP.md`).

---

## 1. Phase Dependency Graph

```mermaid
flowchart LR
    P0["Phase 0\nAudit & Design\n(Current Gate)"] --> P1["Phase 1\nFoundation, DB\n& Dataset Seed"]
    P1 --> P2["Phase 2\nAuth, Eval Token,\nCommerce & Guardrails"]
    P2 --> P3["Phase 3\nRemote MCP Server\n(/mcp Streamable HTTP)"]
    P3 --> P4["Phase 4\nGenie Multi-Turn Agent\n& Streaming Traces"]
    P2 --> P5["Phase 5\nNext.js Frontend\n& SSE Live Tracking"]
    P4 --> P5
    P5 --> P6["Phase 6\nBonus Features\n(Memory, Voice, Hinglish,\nGroups, Weather/Time)"]
    P6 --> P7["Phase 7\n40-Intent Eval, Red-Team,\nDeployment & Demo Prep"]
```

---

## 2. Detailed Phase Breakdown & Exit Criteria

### Phase 1 — Repository Scaffolding, PostgreSQL & Idempotent Seeding
- **Deliverables:** `docker-compose.yml` (`postgres:16-alpine` + backend Dockerfile pinning Python 3.12 for clean wheel support), FastAPI skeleton + `/health`, Alembic migration `0001_initial_schema.py`, `.env.example`, `.gitignore`, idempotent `seed.py` verifying SHA-256 hashes of immutable raw dataset files and seeding all 120 restaurants + 3,000 dishes verbatim (`R001`–`R120`, `D0001`–`D3000`).
- **Exit Criteria:** Clean DB boot → migration → seed twice (idempotent counts: 120 / 3,000 / 9 closed / 8 injected untouched) → `R001` & `D0001` spot checks pass.

### Phase 2 — Auth, `POST /api/eval/token`, Deterministic Policy Engine & Commerce Core
- **Deliverables:** Argon2id password hashing, JWT + `jti` revocation, signup/login/logout, profile & address CRUD, `POST /api/eval/token` (all 4 diets, isolated fresh user, city centroid address), pure deterministic `policy/guardrails.py` (`diet`, `allergen`, `budget`, `is_open`, `>₹2,000`, `advisory_notes`), Haversine ETA engine, versioned cart + automatic confirmation invalidation, atomic `preview_order` → `place_order`, order state machine + simulator + cancel + SSE `/api/orders/{id}/events`.
- **Exit Criteria:** L1 + L2 pytest suites 100% green including **10-way concurrent `place_order` race test**, all 9 closed restaurants blocked, all 4 diets enforced, post-edit confirmation invalidated, exact integer paise boundary tests (`₹1999.99`, `₹2000.00`, `₹2000.01`).

### Phase 3 — Authenticated Remote MCP Server (`/mcp`)
- **Deliverables:** `FastMCP("Twiggy Genie MCP", stateless_http=True, json_response=True)` mounted at `/mcp` with explicit FastAPI lifespan forwarding, `BearerAuthMiddleware` (401 on missing/invalid/revoked), all 8 typed Pydantic v2 MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`), `UNTRUSTED_VENDOR_TEXT` description envelope, structured `isError` responses, audit logging.
- **Exit Criteria:** Official `mcp` Python SDK Streamable HTTP client connects over HTTP with Bearer token from `POST /api/eval/token`, lists all 8 typed tools, completes full `search → menu → add → view → preview → place → track → cancel` lifecycle, rejects unauthorized/replay/closed/allergen/budget/>₹2,000 attacks.

### Phase 4 — Genie Multi-Turn Agent & Streaming Tool-Call Traces
- **Deliverables:** Pluggable Groq / Gemini tool-calling adapter (`providers.py`), `orchestrator.py` calling the **same** `/mcp` endpoint via official MCP ClientSession (zero DB bypass!), SSE streaming `POST /api/chat` emitting `token`, `tool_start`, `tool_result`, `policy_decision`, `confirmation_required`, `done`, server-tracked two-step approval gate (`pending_actions`) enforcing explicit user consent and distinct second turn for `>₹2,000`, clarifying-question behavior, Hinglish understanding.
- **Exit Criteria:** Multi-turn streaming agent completes ordering, asks clarifying questions on vague prompts, refuses allergens safely, resists all 8 injected descriptions in live LLM runs, never places orders in Turn 1, blocks unapproved `>₹2,000` second-step bypass.

### Phase 5 — Next.js + TypeScript Frontend
- **Deliverables:** Modern, responsive Next.js App Router UI:
  - Auth (`/login`, `/signup`) & Profile/Allergens/Diet/Budget/Addresses management (`/profile`)
  - Genie Chat (`/chat`) with streaming tokens, collapsible **Tool-Call Trace & Policy Inspector**, visual Cart Preview approval card + dedicated **>₹2,000 secondary approval modal**
  - Browse Restaurants (`/restaurants`) & Menu (`/restaurants/[id]`) with safety badges, honest advisory notes, ETA estimates, and closed indicators
  - Cart (`/cart`), Order History & **Live SSE Order Tracker** (`/orders/[id]`) with cancel button & reconnect support
  - MCP Connect helper panel showing user's endpoint URL + safe copyable config snippet for Claude Desktop / Cursor
- **Exit Criteria:** Full browser verification across auth, search, chat ordering, preview/approval, live SSE tracking, and cancellation with zero console errors.

### Phase 6 — Bonus Features (Real Integrations, Zero Fakes)
- **Deliverables:**
  1. Persistent Preference Memory (`preference_memories` DB + profile toggle/viewer; strictly advisory!)
  2. Voice Input & Output (Web Speech API + real Groq Whisper `/api/voice/transcribe` fallback for Hindi/Hinglish)
  3. Hinglish Ordering polish + 5 E2E Hinglish verification tests
  4. Collaborative Group Ordering (`/groups/[id]`, invite links, per-member safety validation, union-allergen warning banner, host-only checkout with >₹2,000 dual-ack)
  5. Time & Weather-Aware Recommendations (real **Open-Meteo** API with 10-min cache + honest `unavailable` fallback + IST meal slots + `18:00-02:00` overnight wrap parser)
- **Exit Criteria:** Each bonus feature verified live with real automated tests and captured evidence.

### Phase 7 — Full 40-Intent Evaluation, Red-Team Audit, Hardening & Submission Prep
- **Deliverables:** Run `eval/run_eval.py` against **all 40 `intents.json` scenarios**, full red-team suite (all 8 injected + 9 closed + race + IDOR + bypass), fix any genuine regressions discovered, run secret scan, verify Docker clean-start reproducibility, prepare live deployment configs, record authentic demo walkthrough notes & README (including honest dataset audit findings & interview defense notes!).
- **Exit Criteria:** Reproducible `eval/reports/latest.json` + `.md` generated from live execution, zero critical safety violations, clean git history, ready for submission & 15–20 min AI walkthrough interview.

---

## 3. Risk Register & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| **Python 3.14 wheel incompatibility** (host has Python 3.14.11; `psql` not installed locally) | Medium | Medium | Run backend inside Docker with pinned `python:3.12-slim` (and/or local `.venv` with 3.12/3.13) + `postgres:16-alpine` in `docker-compose.yml` |
| **LLM rate limits / latency during 40-intent eval** | Medium | Medium | Pluggable Groq + Gemini providers, exponential backoff retry on 429, configurable eval delay, cache-free honest fresh runs |
| **LLM tries to bypass `>₹2,000` or call `place_order` prematurely** | High | Critical | Orchestrator server-side `pending_actions` gate + backend atomic `confirmation_id` + `big_order_ack` gate (never rely on prompt alone!) |
| **Dataset gaps (`Pune` Paneer Biryani, `Spice House 7`, zero soy-free Chinese)** | Certain (already audited!) | Medium | Zero hallucination policy; clear honest messaging + safe alternatives; documented clearly in `DATASET_AUDIT.md` and `EVALUATION_PLAN.md` |
| **Overnight `open_hours` (`18:00-02:00`) timezone bugs** | Low | Low | Dedicated unit tests anchored in `Asia/Kolkata` covering 23:30, 01:30, 02:30, 17:59, 18:00; `is_open` remains authoritative order gate |

---

## 4. Open Questions / Approval Gate Before Phase 1

Please confirm the following before I write any application code:
1. **Primary LLM Provider:** Prefer **Groq** (fast tool-calling + built-in Whisper STT) or **Gemini** (`gemini-2.5-flash` / tool-calling) as default? *(We'll build a clean pluggable adapter supporting both — just confirming which API key you'll provide in `.env`.)*
2. **Delivery Fee & GST Modeling:** Approve transparent commerce pricing (`₹29` base delivery fee up to 3 km + `₹8/km` capped at `₹69`, plus `5%` restaurant GST), with **all** budget / `max_total` checks enforced strictly against the final `total_paise`?
3. **Runtime Strategy:** Approve **Docker Compose** (`postgres:16-alpine` + Python 3.12 FastAPI container + Next.js) given local `psql` isn't installed and host Python is `3.14.11`?
4. **Approval to Proceed:** Reply **"Approved — proceed to Phase 1"** (with any adjustments) to begin scaffolding and seeding.
