# PHASE3_IMPLEMENTATION_REPORT.md — Twiggy Genie Phase 3 Report

> **Base Commit:** `e0d1497` (Phase 2 Commerce API)
> **Status:** **Phase 3 Complete — Awaiting Explicit Approval Before Phase 4 (Multi-Turn Genie Agent)**
> **SDK:** Official Python MCP SDK **`mcp==1.30.0`** (protocol version **`2025-11-25`**, Streamable HTTP)
> **Exact Endpoint:** `http://127.0.0.1:8000/mcp` (zero HTTP 307 redirect, zero `/mcp/mcp` double-mount)

---

## 1. Files Created & Modified

### New Files
- `backend/app/mcp_server/__init__.py`
- `backend/app/mcp_server/errors.py` — Stable MCP error code mapping (`AUTH_REQUIRED`, `INVALID_TOKEN`, `DIET_VIOLATION`, `ALLERGEN_VIOLATION`, `BUDGET_EXCEEDED`, `RESTAURANT_CLOSED`, `CART_EMPTY`, `CONFIRMATION_REQUIRED`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_ALREADY_USED`, `CONFIRMATION_INVALIDATED`, `HIGH_VALUE_ACK_REQUIRED`, `ORDER_NOT_FOUND`, `INVALID_ORDER_TRANSITION`, etc.) returning `CallToolResult(..., isError=True, structuredContent=...)`.
- `backend/app/mcp_server/observability.py` — Sanitized in-process metrics (`calls`, `successes`, `errors`, `error_codes`, `avg`/`p50`/`p95` latency) and structured logs (never logging bearer tokens, `confirmation_id`, `big_order_ack_token`, passwords, or PII).
- `backend/app/mcp_server/auth.py` — `McpBearerAuthMiddleware` enforcing Bearer JWT + DB `user_sessions` `jti` verification on EVERY `/mcp` request (`initialize`, `tools/list`, `tools/call`) with request-scoped `ContextVar`.
- `backend/app/mcp_server/server.py` — `FastMCP(stateless_http=True, json_response=True, streamable_http_path="/mcp")` exposing 8 mandatory + 7 supporting typed tools delegating strictly to Phase 2 pure services (zero duplicate logic, zero shadow carts).
- `tests/test_mcp_integration.py` — Real-process Uvicorn + official `mcp.client.streamable_http.streamablehttp_client` & `ClientSession` adversarial/concurrency integration suite.
- `PHASE3_IMPLEMENTATION_REPORT.md` (this report).

### Modified Files
- `backend/app/main.py` — Custom `_ExactPathASGIRoute("/mcp", ...)` (no 307 redirect), `async with mcp.session_manager.run():` lifespan forwarding, CORS headers for `Mcp-Session-Id` & `MCP-Protocol-Version`, and sanitized `GET /health/mcp` metrics endpoint.
- `backend/pyproject.toml` & `backend/requirements.lock.txt` — Pinned `mcp>=1.9.0,<2.0.0` (resolved `mcp==1.30.0`, 83 locked packages).
- `.github/workflows/ci.yml` — Added `docker-compose-parity` job (**unexecuted** on this host; see §7).
- `README.md`, `ARCHITECTURE.md`, `MCP_CONTRACT.md`, `THREAT_MODEL.md`, `REQUIREMENTS_TRACEABILITY.md`.

---

## 2. All Exposed MCP Tools (15 Total)

### Mandatory (8)
| Tool | Annotations | Delegates To |
|---|---|---|
| `search_restaurants` | `readOnlyHint=True` | `catalog_service.search_restaurants` |
| `get_menu` | `readOnlyHint=True` | `catalog_service.get_menu` |
| `add_to_cart` | `readOnlyHint=False, destructiveHint=False` | `cart_service.add_to_cart` |
| `view_cart` | `readOnlyHint=True` | `cart_service.view_cart` |
| `preview_order` | `readOnlyHint=False, destructiveHint=False` | `order_service.preview_order` |
| `place_order` | `readOnlyHint=False, destructiveHint=True` | `order_service.place_order` |
| `track_order` | `readOnlyHint=True` | `order_service.track_order` |
| `cancel_order` | `readOnlyHint=False, destructiveHint=True` | `order_service.cancel_order` |

### Supporting (7)
| Tool | Purpose |
|---|---|
| `update_cart_item` | Multi-turn quantity adjustment with safety recheck & confirmation invalidation |
| `remove_from_cart` | Multi-turn item removal & confirmation invalidation |
| `clear_cart` | Clear cart cleanly & invalidate confirmations |
| `substitute_cart_item` | Atomic dish substitution (preserves prior cart on failure) |
| `authorize_budget_override` | Explicit one-time over-budget authorization (never alters saved profile budget) |
| `acknowledge_high_value` | Server-validated secondary ack minting `big_order_ack_token` for orders `>₹2,000` |
| `get_user_profile` | Read-only inspection of own diet, normalized allergens, city, budget |

Verified programmatically in `test_mcp_tool_discovery_schemas_and_annotations`: **zero** tools accept `user_id`, `owner_id`, `is_admin`, `admin`, `trust_level`, `preapproved`, `bypass_policy`, `override_diet`, or `override_allergens`.

---

## 3. Actual Test Counts (`pytest -v --tb=short`)

- **Result:** **46 passed, 0 failed, 0 errors** in **`26.32s`** (real PostgreSQL `18.6`, Python `3.14.11`).
  - Phase 1 tests: 24/24 preserved and passing.
  - Phase 2 tests: 16/16 preserved and passing.
  - Phase 3 real Streamable HTTP MCP tests (`tests/test_mcp_integration.py`): **6/6 passing** over a real separate Uvicorn OS subprocess:
    1. `test_mcp_exact_path_no_redirect_and_auth_rejections` — missing, malformed, garbage, `alg:none`, tampered, expired, wrong-type (`refresh`), and revoked (`logout`) tokens all return HTTP `401` with `AUTH_REQUIRED`/`INVALID_TOKEN`; `/mcp/mcp` returns `404`.
    2. `test_mcp_tool_discovery_schemas_and_annotations` — all 15 tools discovered with typed schemas, descriptions, annotations, and zero forbidden args.
    3. `test_mcp_full_mandatory_order_lifecycle_and_supporting_tools` — `get_user_profile` → `search_restaurants` → `get_menu` → `add_to_cart` → `update_cart_item` → `substitute_cart_item` → `remove_from_cart` → `clear_cart` → `preview_order` (`CART_EMPTY`) → `add_to_cart` → `view_cart` → `preview_order` → `place_order` → replay (`CONFIRMATION_ALREADY_USED`) → `track_order` → `cancel_order` → double cancel (`INVALID_ORDER_TRANSITION`).
    4. `test_mcp_adversarial_closed_diet_allergen_injections_and_errors` — all 9 closed venues (`RESTAURANT_CLOSED`), all 8 poisoned descriptions (`UNTRUSTED_VENDOR_TEXT`), supplementary metadata enforcement (`Fish Fry` + `Bhel Puri` → `ALLERGEN_VIOLATION`), allergen alias (`maida` → `gluten`), `jain` & `eggetarian` violations, unknown tool, invalid qty, fake confirmation (`CONFIRMATION_REQUIRED`), unknown order (`ORDER_NOT_FOUND`).
    5. `test_mcp_budget_override_high_value_expiry_and_invalidation` — `BUDGET_EXCEEDED`, `authorize_budget_override` leaving saved profile budget unchanged, `HIGH_VALUE_ACK_REQUIRED`, server-issued `big_order_ack_token`, exact `₹2,000` (`200_000` paise) boundary, cart-edit & profile-edit invalidation (`CONFIRMATION_INVALIDATED`), expired token (`CONFIRMATION_EXPIRED`).
    6. `test_mcp_ten_way_concurrent_checkout_and_multiuser_isolation` — **10-way simultaneous `place_order` via real MCP HTTP**: **1 succeeded, 9 rejected**, strictly **1 row in `orders`**; cross-user confirmation steal / track / cancel blocked; **8 independently authenticated users running concurrently** showed zero identity leakage; `/health/mcp` snapshot contained zero bearer tokens or confirmation IDs.

---

## 4. Real Official MCP Client Verification & Measured Latency

Executed against live Uvicorn (`http://127.0.0.1:8000/mcp`, protocol `2025-11-25`, `mcp==1.30.0`):
```text
READY: 200 {'status': 'ready', 'service': 'Twiggy Genie', 'version': '0.1.0', 'database': 'ok'}
UNAUTH /mcp: 401 {'error': {'code': 'AUTH_REQUIRED', ...}}
INIT: server=Twiggy Genie MCP version=1.30.0 protocol=2025-11-25 elapsed_ms=21.43
TOOLS COUNT: 15
```

| Tool | Client Round-Trip (ms) | Server Tool Execution (ms, `/health/mcp`) | Outcome |
|---|---:|---:|---|
| `search_restaurants` | `39.65` | `23.40` | `isError=False` (`2` matches, `R001` first) |
| `get_menu` | `20.82` | `6.79` | `isError=False` (`18` safe, `7` excluded) |
| `add_to_cart` | `56.39` | `35.65` | `isError=False` (`ver=2`, `34300` paise) |
| `view_cart` | `47.48` | `19.11` | `isError=False` (`[('D0001', 1)]`) |
| `preview_order` | `44.20` | `18.32` | `isError=False` (`conf_...`, `34300` paise) |
| `place_order` (valid) | `41.21` | `27.12` (p50 of 2 calls) | `isError=False` (`TWG-20261221-3B1DD8`) |
| `place_order` (replay) | `18.46` | *(avg 15.00 ms w/ valid)* | `isError=True` (`CONFIRMATION_ALREADY_USED`) |
| `track_order` | `23.04` | `5.97` | `isError=False` (`placed`, `1` event) |
| `cancel_order` | `41.78` | `18.77` | `isError=False` (`cancelled`) |

*(Dev DB cleaned immediately afterwards.)*

---

## 5. Genuine MCP Inspector CLI Verification

Command executed live:
```bash
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp \
  --transport http --header "Authorization: Bearer $evTok" --method tools/list
```
Result: **Succeeded cleanly (exit code 0)**, returning full JSON Schema tool definitions starting with `search_restaurants` (`inputSchema.properties.query`, `city`, `cuisine`, etc.).

---

## 6. Scans & Static Analysis
- `ruff check backend/app tests scripts` → **All checks passed!**
- `ruff format --check backend/app tests scripts` → **43 files already formatted**
- `pip-audit --skip-editable` → **No known vulnerabilities found** (83 locked packages)
- Static secret scan & git staged check → **0 secrets or `.env` files committed**

---

## 7. Known Limitations & Remaining Deployment Blockers
1. **Docker Compose (`postgres:16-alpine` + `python:3.12-slim`) unexecuted on this host:** Docker Desktop daemon remains offline locally. Added a `docker-compose-parity` job in [ci.yml](file:///d:/AI_Hackathon/.github/workflows/ci.yml), which has **NOT been executed yet** — do not treat it as passing until pushed to GitHub Actions or run on a Docker-enabled host.
2. **In-process metrics & rate limiter:** Both `mcp_metrics` and `rate_limiter` are process-local (fine for single-instance deployment; move to Prometheus/Redis if scaled horizontally).
3. **Human consent note:** Possession of a `confirmation_id` proves a valid server-side preview and transaction binding, **not** cryptographic human consent. The Phase 4 Genie agent MUST independently enforce explicit user approval before calling `place_order`.
4. **DNS rebinding protection flag:** Currently `enable_dns_rebinding_protection=False` so `localhost`/`127.0.0.1`/container/public hosts all work cleanly behind reverse proxies. Enable with explicit `allowed_hosts` allowlist in production deployment.

---

## 8. Next Step
Ready for **Phase 4 — Multi-Turn Genie Agent & Streaming Tool-Call Traces** (Groq default, Gemini configurable fallback, calling `/mcp` via official MCP SDK client with zero DB bypass, explicit human-approval turn gate, clarifying questions, Hinglish support, and SSE traces). Reply **"Approved — proceed to Phase 4"** when ready.
