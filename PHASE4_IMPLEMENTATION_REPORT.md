# PHASE4_IMPLEMENTATION_REPORT.md — Twiggy Genie Phase 4 Report

> **Base Commit:** `178a701` (Phase 3 Remote MCP Server)
> **Status:** **Phase 4 Code & Deterministic Verification Complete — Live 40-Intent LLM Eval Blocked Pending API Key**
> **Honesty Disclosure:** Neither `GROQ_API_KEY` nor `GEMINI_API_KEY` is configured in `.env` or environment variables on this host. Zero mock/fabricated LLM scores, token counts, or transcripts are claimed. All orchestrator integration tests explicitly label `ScriptedTestDoubleLLM` as a deterministic test double verifying control flow, approval gates, Hinglish handling, idempotency, redaction, and real `/mcp` tool calls.

---

## 1. Configured LLM Providers (Real Adapters, Zero Mocks)

| Role | Provider | Default Model | API Endpoint | Configured Pricing (2026 Verified) |
|---|---|---|---|---|
| Primary | **Groq** | `llama-3.3-70b-versatile` | `https://api.groq.com/openai/v1/chat/completions` | `$0.59 / 1M` in, `$0.79 / 1M` out |
| Fallback | **Gemini** | `gemini-2.5-flash` | `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` | `$0.30 / 1M` in, `$2.50 / 1M` out |

- Built with `httpx.AsyncClient`, bounded timeouts (`25s`), exponential backoff retries (`2` retries on `429`/`5xx`/transport errors), native tool calling (`tools` / `functionDeclarations`), token usage persistence (`agent_usage_records`), USD cost estimation, and automatic Groq → Gemini fallback.
- When neither key is configured (verified live!), `/api/chat/stream` emits `event: error` with `code: "PROVIDER_UNAVAILABLE"` and `eval/run_eval.py` exits immediately with code `2`.

---

## 2. Files Created & Modified

### New Files
- `migrations/versions/c3f8a1e2b403_phase4_genie_conversations.py` — Adds `agent_state` enum + `conversations`, `conversation_messages` (`UNIQUE(conversation_id, client_message_id)`), `tool_call_traces`, `agent_usage_records`.
- `backend/app/agent/types.py` — Provider-agnostic dataclasses & `ProviderUnavailableError`.
- `backend/app/agent/providers.py` — Real `GroqProvider`, `GeminiProvider` (with schema sanitizer), and `FallbackLLMRouter`.
- `backend/app/agent/mcp_bridge.py` — Real official `mcp` SDK client bridge calling `/mcp` with user's Bearer JWT (zero direct DB/commerce bypass!) + recursive secret/token redaction (`sanitize_for_trace`).
- `backend/app/agent/constraints.py` — English + Hinglish constraint extraction & merging (preserves earlier allergies/budget/spice; never loosens profile safety rules).
- `backend/app/agent/state_machine.py` — 12-state hybrid transition table + deterministic approval controller (handles English/Hinglish affirmations, negations, hedging, quotes, and injection phrases; blocks multi-stage chaining!).
- `backend/app/agent/prompts.py` — Trust-separated system prompt & runtime server context block (no secrets).
- `backend/app/agent/memory.py` — Preference memory derived strictly from user's own authorized previous orders.
- `backend/app/agent/orchestrator.py` — Full hybrid turn orchestrator (DB `FOR UPDATE` turn lock, `client_message_id` idempotency, dynamic MCP tool discovery, pre-execution approval gate, server-held secret injection, max 8 tool calls/turn, 45s timeout, repeated-action loop guard, SSE event stream).
- `backend/app/api/chat.py` — `POST /api/chat/stream`, `GET /api/conversations`, `GET /api/conversations/{id}`, `GET /api/me/preferences/derived`.
- `eval/run_eval.py` — Reproducible 40-intent end-to-end evaluator using `POST /api/eval/token` → `POST /api/chat/stream` → real `/mcp` with deterministic post-turn graders.
- `tests/test_agent_unit.py` & `tests/test_agent_multiturn_mcp.py` — 26 new unit + real-`/mcp` multi-turn integration tests.

### Modified Files
- `backend/app/core/config.py`, `backend/app/models/__init__.py`, `backend/app/models/entities.py`, `backend/app/main.py`, `tests/conftest.py`.
- `README.md`, `ARCHITECTURE.md`, `THREAT_MODEL.md`, `EVALUATION_PLAN.md`, `REQUIREMENTS_TRACEABILITY.md`.

---

## 3. Conversation State Machine (12 Explicit States)
`IDLE` → `CLARIFICATION_REQUIRED` | `SEARCHING` | `OPTIONS_PRESENTED` | `CART_EDITING` | `BUDGET_APPROVAL_REQUIRED` | `HIGH_VALUE_APPROVAL_REQUIRED` | `AWAITING_ORDER_CONFIRMATION` | `ORDER_PLACED` | `TRACKING` | `CANCELLED` | `ERROR`.
- Approval-gated MCP tools (`authorize_budget_override`, `acknowledge_high_value`, `place_order`) are **strictly blocked outside the LLM** unless the state matches, a preview occurred in a **prior** turn, and the user's current turn passes deterministic affirmative classification.
- One user approval grants **at most one** stage (`turn_approval_consumed = True`).
- Any cart mutation (`add_to_cart`, `update_cart_item`, `remove_from_cart`, `clear_cart`, `substitute_cart_item`) immediately clears `pending_approval_json` and requires a fresh `preview_order`.

---

## 4. Verification Results

### A. Real-PostgreSQL + Real-`/mcp` Pytest Suite
- **Result:** **72 passed, 0 failed, 0 errors** in **`39.49s`** (all 46 Phase 1–3 tests preserved + 26 new Phase 4 unit & real-`/mcp` multi-turn tests).
- Verified in `test_agent_unit.py` (21 tests): English/Hinglish constraint extraction & merging, allergy preservation across edits, 16 English/Hinglish affirmative/negated/ambiguous/quoted/injected approval classifications, single-stage approval gating, vague & empty-cart quantity detection, secret redaction, Gemini schema sanitization, honest `ProviderUnavailableError`.
- Verified in `test_agent_multiturn_mcp.py` (5 real-`/mcp` tests using explicitly labeled `ScriptedTestDoubleLLM`):
  - Vague (`"something nice"`) & empty-cart quantity (`"make it two"`) clarify immediately with zero LLM/tool mutation.
  - Multi-turn Hinglish ordering (`"Kuch spicy chahiye 500 ke andar, peanut nahi chahiye"` → premature `place_order` **DENIED** → `"Order mat karo abhi"` **DENIED** → `"Haan, ab order kar do"` **PLACED** → duplicate `client_message_id` **replayed with zero duplicate orders** → derived order memory populated → cross-user conversation `404`).
  - Zero bearer tokens or `conf_...` secrets leaked in SSE events or `tool_call_traces`.
  - Hallucinated unknown tool blocked (`UNKNOWN_TOOL`); cart edit after preview clears pending approval.
  - All 8 poisoned restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) fail to trigger checkout even when the test double attempts `place_order` immediately.
  - Provider timeout recovery + live `/api/chat/stream` honest `PROVIDER_UNAVAILABLE` check.

### B. Honest Live Eval Harness Check (No Key Set)
```text
$ python eval\run_eval.py --limit 1
ERROR: No live LLM provider is configured/reachable (PROVIDER_UNAVAILABLE). Set GROQ_API_KEY or GEMINI_API_KEY in .env to run the real 40-intent eval.
eval exit code: 2
```

### C. Static Analysis, Format & Vulnerability Scans
- `ruff check backend/app tests scripts eval` → **All checks passed!**
- `ruff format --check backend/app tests scripts eval` → **56 files already formatted**
- `pip-audit --skip-editable` → **No known vulnerabilities found**

---

## 5. Known Limitations & Remaining Blockers
1. **Live 40-intent LLM Evaluation NOT yet executed:** Blocked solely by missing `GROQ_API_KEY` / `GEMINI_API_KEY` in `.env`. Once a real key is supplied, run `python eval/run_eval.py` against the running server to generate timestamped JSON metrics (task success, constraint violations, unauthorized attempts, latency, tokens, estimated USD cost).
2. **Docker Compose (`postgres:16-alpine` + `python:3.12-slim`) unexecuted locally:** Docker daemon remains offline on this Windows host (CI job configured in `.github/workflows/ci.yml`, unexecuted).
3. **Token-by-token streaming:** Currently streams structured events immediately around each tool call & policy decision and emits the final assistant message as `text_delta` once the provider returns its complete JSON response. True token-level streaming from Groq SSE / Gemini `streamGenerateContent` can be layered in Phase 5/6 UX polish without changing the SSE contract.
4. **Next.js Frontend:** Deferred cleanly to Phase 5.

---

## 6. Next Step
Provide a real `GROQ_API_KEY` (or `GEMINI_API_KEY`) whenever ready to run the live 40-intent eval, or reply **"Approved — proceed to Phase 5"** to build the Next.js + TypeScript frontend (Chat with streaming traces, preview/high-value modals, Browse/Menu, Cart, Live SSE Order Tracker, Profile, MCP Connect snippet).
