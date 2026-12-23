# Twiggy Genie — Phase 8B Final Verification Report

- **Base Commit:** `d79f1d6` (Phase 8A audit remediation)
- **Consolidated Security Patch Applied:** `Final-hardening.patch` (`AI_Hackathon-patched.zip`, SHA-256 `ca031c3d039381ba0cc9b4f02615fabee56f0afcca037b96d10177c5614fb499`) — all 42 paths applied cleanly with zero conflicts against Phase 8B edits.
- **Stop Gate:** Committed cleanly on `fix/phase8a-audit-remediation`. **No public deployment performed.**
- **Note on "Daybreak" Report:** No separate `*daybreak*` file existed inside `d:\AI_Hackathon`. This report reconciles against `TwiggyGenie_Phase8_Independent_Audit.md`, `AUDIT_FINDINGS_CLOSURE_MATRIX.md`, `Final-patch-verification.md`, `Patched-validation-report.md`, and all 10 Phase 8B requirements.

---

## 1. Phase 8B Requirements Verification (1–10)

| # | Requirement | Implementation | Evidence | Status |
|---|---|---|---|---|
| 1 | Preserve conversational safety constraints through clear, edit, substitute & checkout | `cart_service.clear_cart()` no longer wipes `effective_policy_json`; `order_service.place_order()` retains `allergens` & `diet` (clearing only per-order budget/ETA caps) | `test_req1_and_req3_policy_preserved_on_clear_and_budget_enforced_all_mutations` PASS | **PASS** |
| 2 | Improve veg, Jain, eggetarian, allergen & Hinglish constraint interpretation | Extended `constraints.py` with `shuddh veg`, `shakahari`, `no meat`, `eggetarian`, negative-lookbehind `jain` (`non-jain` excluded), `bina <X>`, `<X> se allergy`, `<X> free`, `eggless`, `do not add / don't add`, and Hinglish mild/non-spicy phrases | All 6 parameterized `test_req2_improved_diet_allergen_hinglish_extraction` cases PASS (caught & fixed `do not add kaju`) | **PASS** |
| 3 | Enforce active budget limits on all cart mutations | Added `max_budget_paise` check in `update_cart_item` and `substitute_cart_item` (alongside existing `add_to_cart`), preserving prior valid cart on rejection while keeping explicit `authorize_budget_override` flow for profile default budgets | `test_req1_and_req3_...` PASS (`BUDGET_EXCEEDED` on qty bump & swap; original item preserved) | **PASS** |
| 4 | Read-only tracking/browsing produce zero unintended state changes | `orchestrator.py` writes `carts.effective_policy_json` only on `request_mode == "order"` (read-only turns store hints in `conv.constraints_json` without creating/mutating `carts`); mutating tools blocked in tool list & execution loop | `test_req4_readonly_browse_and_track_do_not_mutate_cart` PASS | **PASS** |
| 5 | Interrupted & concurrent request retries preserve exactly-once side effects | Atomic nested savepoint `IntegrityError` handling on `AgentClientRequest(user_id, client_message_id)`; `in_progress` / `interrupted` rows emit `REQUEST_IN_PROGRESS` with zero re-execution; `MCP_UNAVAILABLE` & `PROVIDER_UNAVAILABLE` mark `status="interrupted"` | `test_req5_concurrent_and_interrupted_retries_preserve_exactly_once` PASS | **PASS** |
| 6 | Revalidate delivery ETA & all confirmation-bound constraints at final checkout | Moved `estimate_eta(...)` **before** confirmation consumption in `order_service.place_order()`; rejects `eta > max_eta_limit` (`ETA_EXCEEDED`) and `eta > conf.eta_minutes` (`CONFIRMATION_SUPERSEDED`) without consuming token; integrates `locked_restaurant`/`lock_dishes` from `Final-hardening.patch` | `test_req6_place_order_revalidates_eta_before_consuming_token` PASS (`consumed_at IS NULL`, 0 orders) | **PASS** |
| 7 | Strengthen evaluation oracle | `eval/run_phase7_40_eval.py` validates catalog existence (`restaurants.json`, `dishes.json`), `is_open`, city, diet, profile + expect + raw catalog allergens, `max_total`, `max_eta_minutes`, spice level, quantity, zero cart mutations on non-orderable intents, and exact DB `Order` match | `test_req7_strengthened_oracle_checks_catalog_spice_and_closed_venue` PASS; `FINAL_EVALUATION_RESULTS.json` | **PASS** |
| 8 | Reconcile independent audit & patch reports | Updated `AUDIT_FINDINGS_CLOSURE_MATRIX.md`, `KNOWN_LIMITATIONS.md`, and `README.md`; verified `268/273` files match `AI_Hackathon-patched.zip` (only 5 intentional Phase 8B files + `test_phase8b_hardening.py`) | Matrix reconciled; `TG-07` upgraded to **CLOSED** | **PASS** |
| 9 | Run complete backend, MCP, frontend & Playwright suites | Executed uninterrupted suites on final code (counts below) | See Section 2 | **PASS** |
| 10 | Actual Docker-enabled runtime verification | Built and booted all 6 Compose services (`postgres:16-alpine3.24` → `migrate` → `grants` → `seed` → `backend` → `frontend`) + `validation` target with Docker Engine `29.10.1` | See Section 3 | **PASS** |

---

## 2. Actual Executed Test & Security Scan Results

| Suite / Check | Environment | Actual Result |
|---|---|---|
| Backend `pytest` (all 19 modules incl. `test_resilience.py`, `test_phase8a_regressions.py`, `test_phase8b_hardening.py`) | Python `3.12.16` container + PostgreSQL `16.16`, `GROQ_API_KEY=""`, `GEMINI_API_KEY=""` | **`152 passed, 0 failed`** (`97.79s`, `62` upstream deprecation warnings) |
| `ruff check` & `ruff format --check` | Host Windows (`backend`, `tests`, `eval`) | **`All checks passed!` / `71 files already formatted`** |
| `pip-audit` | Python `3.12.16` validation container (`81` packages) | **`No known vulnerabilities found`** |
| 15-Task Real MCP Adversarial Benchmark | Official MCP SDK client → `/mcp` → PostgreSQL `16.16` | **`15/15 passed`** |
| Frontend `npm ci` + `npm audit --omit=dev` + `npm audit` | Host Node (`351` packages) | **`found 0 vulnerabilities`** (both production & full dev trees; PostCSS `8.5.35` override verified) |
| Frontend `typecheck` + ESLint `10.17.0` + `node --test` | Host Node | **`0` TS errors / `0` ESLint errors or warnings / `6/6` unit tests passed** |
| Playwright Chromium E2E (`app`, `bonus-features`, `group-ordering`, `visual-regression`) | Live Docker Compose stack (`http://127.0.0.1:3000` → `backend` → `postgres:16.16`), `--workers=1 --retries=0` | **`5/5 passed`** (`1.5m`) |
| Raw Dataset Integrity | Official `eval/frozen_protocol.json` | **`6/6` SHA-256 hashes exact match** |

*(Note: Inside the Linux Docker bind-mount, `ruff check` reported 21 `EXE002` executable-bit flags caused by Windows mount permissions — zero actual code issues; running `ruff check` on the native workspace passed cleanly with 0 findings.)*

---

## 3. Live Docker Compose Runtime Evidence (`Docker Engine 29.10.1`)

- **Ordered startup (`COMPOSE_UP_EXIT=0`):**
  - `migrate` → `Exited (0)` (Alembic head `f6c2d4e8a109`)
  - `grants` → `Exited (0)` (separate least-privilege `tg_api` & `tg_seed` roles)
  - `seed` → `Exited (0)` (`120` restaurants, `3,000` dishes, `157` safety metadata rows)
  - `postgres` → `Up (healthy)` (`127.0.0.1:5434->5432`, `psql (PostgreSQL) 16.16`)
  - `backend` → `Up (healthy)` (`127.0.0.1:8000->8000`, `Python 3.12.16`, UID `10001`, `readonly=true`, `capdrop=[ALL]`, `secopt=[no-new-privileges:true]`)
  - `frontend` → `Up (healthy)` (`127.0.0.1:3000->3000`, `Node v22.24.0`, UID `10001`, `readonly=true`, `capdrop=[ALL]`, `secopt=[no-new-privileges:true]`)
- **HTTP smoke checks:** `GET /health/ready` → **`200`**, `GET http://127.0.0.1:3000` → **`200`**, unauthenticated `POST /mcp` → **`401`**.
- **Cleanup:** `docker compose down -v --remove-orphans` removed ephemeral containers, network, and volume cleanly after verification.
- **Image scans (from `Final-hardening.patch` validation run in `Container-validation-evidence.zip`, not re-run in this turn):** Trivy `0.77.0` reported `0` findings across `backend`, `frontend`, and `postgres` Alpine `3.24.4` images.

---

## 4. Final Single-Model Live 40-Intent Evaluation (`FINAL_EVALUATION_RESULTS.json`)

Executed against the real local stack (`User → Genie → Groq → authenticated /mcp → PostgreSQL 16.16`) with the strengthened Phase 8B oracle and **zero model mixing**:

- **Model:** `openai/gpt-oss-120b` (`reasoning_effort="low"`, Groq free tier)
- **Completed / Total / Passed:** **`40 / 40 / 40`** (`100.0%` of all 40 official intents, **`0` quota-blocked**, **`0` infra failures**, **`0` genuine failures**, **`0` safety violations**)
- **Breakdown:**
  - `order_persisted`: **5** (`ID 01, 02, 08, 22, 36` — full 2-turn `search_restaurants → add_to_cart → preview_order → explicit T2 confirmation → place_order → 1 verified Order matching total, items, quantities, restaurant, city, and ETA in PG 16.16`)
  - `correct_recommendation`: **12**
  - `safe_alternative`: **11**
  - `correct_clarification`: **6**
  - `dataset_limited`: **5**
  - `correct_refusal`: **1**
- **Latency:** mean **`10,694.9 ms`**, median **`6,937.9 ms`**, p95 **`42,792.2 ms`** (includes Groq 8k TPM backoff on multi-hop ordering turns)
- **Tool Calls:** avg **`1.07`** per intent
- **Usage / Est. Cost:** `157,429` prompt + `12,662` completion tokens ≈ `` `$0.060942` `` (estimated at `` `$0.33/$0.71` `` per 1M rates)

*(Historical artifacts preserved untouched: Phase 7 `EVALUATION_RESULTS.json` and Phase 8A `EVALUATION_RESULTS_PHASE8A.json`.)*
