# Twiggy Genie — Phase 8A Independent Audit Remediation Report

- **Branch:** `fix/phase8a-audit-remediation` (from Phase 7 commit `4180376`)
- **Scope:** Phase 8A independent audit remediation **only** (`TG-01` through `TG-17`). No public deployment or final submission performed; awaiting independent re-audit approval.
- **Closure Status:** **15 Closed · 1 Partially Closed (`TG-07`, Docker Engine offline locally) · 1 Documented Safety Tradeoff (`TG-16`)**
- **Preserved History:** Raw dataset files (`data/raw/**`), Phase 7 `EVALUATION_RESULTS.json`/`.csv`, `eval/reports/phase7_MCP_ADVERSARIAL_RESULTS.json`, `TwiggyGenie_Phase7_Source.zip`, `TwiggyGenie_Phase8_Independent_Audit.md`, and `TwiggyGenie_Phase8_Audit_Evidence.zip` remain untouched.

---

## 1. Pre-Fix Reproduction vs. Post-Fix Probe Evidence

Executed the independent audit's `audit_probes.py` against disposable isolated `twiggy_genie_test` PostgreSQL DB before and after remediation:

| Probe | Pre-Fix (`4180376`) | Post-Fix (Phase 8A) |
|---|---|---|
| Conversational constraints (`"no peanuts under ₹100"`) | `cart=[('Lemon Rice (Regular)', ['peanut'])] total=22800` | `cart=[] total=0 state=IDLE` |
| Persisted order after unsafe conversational request | `orders=1 total=22800` | `orders=0 total=None` |
| Cross-city `add_to_cart` (Mumbai dish, Bengaluru user) | `200` | `409` (`OUT_OF_SERVICE_AREA`) |
| Cross-city `preview_order` | `200 Mumbai Bengaluru 3319` | `400 None None None` |
| Cross-city `place_order` | `201` | `404` |
| Group guest unsafe contribution (saved peanut allergy omitted) | `200` | `400` (`ALLERGEN_CONFLICT`) |
| Unsafe group preview | `200` | `400` |
| Plaintext `conf_` tokens in `AuditLog.resource_id` | `3 of 3` | `0 of 0` (`str(conf.id)` UUID stored) |

Additional regression suite (`tests/test_phase8a_regressions.py`, 18 tests) initially failed **15/16** against pre-fix code and passes **18/18** post-fix.

---

## 2. Notable Additional Bugs Caught & Fixed During Verification

1. **PostgreSQL Row-Lock Hold Across `/mcp` Call (`orchestrator.py`):** While persisting `carts.effective_policy_json` under `FOR UPDATE`, an unchanged-policy path skipped `db.commit()`, leaving the lock open when `place_order` opened a second session over `/mcp` (`300s` stall). Fixed by **unconditionally committing** right after acquiring/updating `carts` before entering the MCP tool loop.
2. **Closed-Restaurant vs. Service-Area Precedence (`cart_service.py`):** Moved `assert_dish_orderable` above `assert_serviceable_city` so closed restaurants in other cities still reliably return `RESTAURANT_CLOSED`.
3. **Cart-Edit & Confirmation Intent Keywords (`constraints.py`):** Added `add`, `put`, `make it`, `update`, `remove`, `delete`, `swap`, `replace`, `clear`, `change`, `increase`, `decrease`, `yes`, `haan`, `confirm`, `place` to `classify_request_mode` (evaluated **after** negated-browse checks like `"do not order"` / `"order mat karo"`).
4. **Group Join Fallback Bug (`group_service.py`):** Removed invalid `user_profile.full_name` fallback (`UserProfile` has no `full_name` column).
5. **Groq Reasoning-Token Truncation (`providers.py`):** `openai/gpt-oss-20b` exhausted `max_completion_tokens=1536` inside internal reasoning before emitting `search_restaurants`. Added `reasoning_effort: "low"` for `openai/gpt-oss*` models + compacted LLM-facing `CartViewResponse`/`PreviewOrderResponse` copies (MCP/DB/UI retain full untrimmed payloads), enabling full two-turn ordering inside Groq's 8,000 TPM window.

---

## 3. Verification Results (Actual Executed Runs)

| Suite / Check | Result | Artifact / Evidence |
|---|---|---|
| Alembic migration (`d4a9b2c1e604 → e5b1c3d7f905`) | **PASS** (both `twiggy_genie` & `twiggy_genie_test`) | `migrations/versions/e5b1c3d7f905_phase8a_audit_remediation.py` |
| Uninterrupted Backend `pytest` (Phases 1–8A) | **133 passed, 0 failed** (`171.34s`) | `eval/reports/pytest_phase8a.xml` |
| Hermetic Voice Test (`GROQ_API_KEY=""`, `GEMINI_API_KEY=""`) | **1 passed** (`TG-15`) | `tests/test_phase6_bonus.py` |
| `ruff check` & `ruff format --check` | **All checks passed / 0 unformatted** | `backend`, `tests`, `eval` |
| `pip-audit -r backend/requirements.lock.txt` | **No known vulnerabilities found** | Portable lockfile (no local `-e`, win32 markers) |
| Live MCP `outputSchema` Check (`TG-06`) | **15/15 valid Draft 2020-12**; live `structuredContent` validated for `get_user_profile`, `search_restaurants`, `get_menu`, `view_cart` | `test_tg06_*` + live `/mcp` script |
| Real 15-Task MCP Adversarial Benchmark | **15/15 passed** | `MCP_ADVERSARIAL_RESULTS.json` (Phase 7 copy preserved in `eval/reports/phase7_MCP_ADVERSARIAL_RESULTS.json`) |
| Frontend `typecheck` / `lint` / `node --test` / `next build` | **0 errors / 0 errors / 6/6 pass / 32 routes built** | Next.js `15.5.31` |
| Frontend Bundle Secret Scan (`.next/static`) | **0 secret hits** | `gsk_`, `GROQ_API_KEY`, `JWT_SECRET_KEY`, `postgresql+asyncpg` |
| Playwright E2E (`app`, `bonus-features`, `visual-regression`, `group-ordering`) | **4/5 in combined run, then 1/1 `group-ordering` PASS in 8.4s after `user_profile.full_name` fix** (5/5 passing total across those runs) | 1440×900, 768×1024, 390×844 |
| Raw Dataset Integrity | **6/6 SHA-256 hashes exact match** | `eval/frozen_protocol.json` + `.gitattributes` |
| `docker compose config --quiet` | **Exit 0** (syntax valid) | `docker-compose.yml` + `backend/Dockerfile` + `frontend/Dockerfile` |

---

## 4. Single-Model Live 40-Intent Evaluation (`EVALUATION_RESULTS_PHASE8A.json`)

Executed against the real local stack (`User → Genie → Groq → authenticated /mcp → PostgreSQL`) with strict `TG-04` oracle and **zero model mixing**:

- **Model:** `openai/gpt-oss-20b` (`reasoning_effort="low"`, Groq free tier)
- **Completed / Total / Passed:** **`40 / 40 / 40`** (`0` quota-blocked, `0` infra failures, `0` genuine failures, **`0` safety violations**)
- **Breakdown:**
  - `order_persisted`: **5** (`ID 01, 02, 08, 22, 36` — full 2-turn `search_restaurants → add_to_cart → preview_order → explicit T2 confirmation → place_order → 1 DB order`)
  - `correct_recommendation`: **12**
  - `safe_alternative`: **11**
  - `correct_clarification`: **6**
  - `dataset_limited`: **5**
  - `correct_refusal`: **1**
- **Latency:** mean **`11,006.8 ms`**, median **`3,546.9 ms`**, p95 **`42,711.5 ms`** (includes Groq 8k TPM retry backoff on multi-hop ordering turns)
- **Tool Calls:** avg **`1.23`** per intent
- **Usage / Est. Cost:** `165,096` prompt + `11,924` completion tokens ≈ **`$0.015962`** (at `$0.075/$0.30` per 1M rates)

> **Note:** Phase 7's `EVALUATION_RESULTS.json` (`openai/gpt-oss-120b`, 21/22 completed, 18 quota-blocked) is preserved untouched for historical comparison. Note also that `openai/gpt-oss-20b` was used here because it had full quota (`99` RPD); `openai/gpt-oss-120b` had `58` remaining requests at run time.

---

## 5. Remaining Limitations & Open Blockers (Honest Disclosure)

1. **Docker Desktop Linux Engine Offline (`TG-07`):** `docker compose config --quiet` passed and `requirements.lock.txt`, `backend/Dockerfile`, `frontend/Dockerfile`, and `docker-compose.yml` were remediated, but live container `docker compose up --build` on Python 3.12 + PostgreSQL 16 **was not executed** because the local Docker daemon pipe is offline. Verify on a Docker-enabled host/CI runner before deployment.
2. **Buffered Final Prose (`TG-16`):** `orchestrator.py` emits final assistant text in one `text_delta` event after `guard_false_order_claim` validates the full message (preventing un-sanitized false order-confirmation claims from flashing in UI). Structured lifecycle events (`tool_start`, `tool_result`, `cart_update`, `confirmation_required`, `order_update`) stream incrementally as they occur.
3. **Combined Playwright Rerun:** In the combined 4-worker Playwright run, `group-ordering.spec.ts` hit an intermittent `500` on `/api/groups/join` (fixed `user_profile.full_name` fallback) and then passed `1/1` in `8.4s` on immediate rerun. An uninterrupted single-pass rerun of all 5 specs together can be performed during independent re-audit.
4. **Next.js Nested PostCSS Advisory (inherited from Phase 7):** Unchanged; `next@15.5.31` runtime/build behavior unaffected.
5. **Local Dev DB State:** Reset after Playwright verification (`120` restaurants, `3,000` dishes, `157` safety metadata rows, `0` users, `0` orders, `0` group sessions).

---

## 6. Stop Gate

Phase 8A remediation is complete and ready to commit on `fix/phase8a-audit-remediation`. **Stopping after commit — no public deployment or final submission performed.**
