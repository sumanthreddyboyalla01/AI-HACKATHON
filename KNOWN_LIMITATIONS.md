# Known Limitations, Security Advisories & Operational Notes

Updated for **Phase 8B** (`d79f1d6` + `Final-hardening.patch` + Phase 8B hardening).

## 1. Container Validation & Deployment Notes
- Verified locally with **Docker Engine `29.10.1`**, **Python `3.12.16`**, **Node `22.24.0`**, and **PostgreSQL `16.16`** (Alpine `3.24.4`).
- Compose executes ordered jobs: `postgres` → `migrate` (`f6c2d4e8a109`) → `grants` (`tg_api` + `tg_seed` least-privilege roles) → `seed` (`120` restaurants, `3,000` dishes, `157` safety metadata rows) → `backend` (UID `10001`, read-only FS) → `frontend` (standalone Next.js, UID `10001`, read-only FS). All published ports bind loopback-only (`127.0.0.1`).
- **Pre-production operator tasks:** Provision HTTPS reverse proxy / TLS termination, set `ALLOW_HTTP_COOKIES=false`, restrict `CORS_ORIGINS` / `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` / `TRUSTED_PROXY_IPS`, configure encrypted off-host PostgreSQL backups (`ops/backup.sh` creates logical dumps excluding roles/grants), and re-scan image digests before rollout.

## 2. Frontend Dependencies (Resolved in Phase 8B)
- **PostCSS advisory resolved:** Next.js `15.5.31` now resolves `postcss@8.5.35` via a scoped npm override. Both `npm audit --omit=dev` and full `npm audit` report **`0 vulnerabilities`**.
- **ESLint 10.17.0:** Uses three scoped npm overrides and `@eslint/compat` because upstream plugin peer ranges still lag ESLint 10; recheck overrides when upgrading Next.js or plugins. Unused Vitest dependency/config removed (unit tests use Node's built-in test runner).
- **Fonts:** Latin variable WOFF2 fonts are self-hosted under `frontend/src/app/fonts/` (licenses in `frontend/public/font-licenses/`); non-Latin scripts fall back to system fonts.

## 3. Buffered Final Assistant Text (`TG-16` Design Tradeoff)
- `orchestrator.py` yields structured lifecycle events (`tool_start`, `tool_result`, `cart_update`, `confirmation_required`, `order_update`) incrementally, while buffering the final assistant prose into one `text_delta` after `guard_false_order_claim` validates the complete message. This intentionally prevents un-sanitized false order-confirmation claims from flashing in the UI.

## 4. Upstream LLM Free-Tier Rate Limits
- Groq free tier enforces **`100` requests/day** and **`8,000` tokens/minute** per model. Both `openai/gpt-oss-120b` (`FINAL_EVALUATION_RESULTS.json`) and `openai/gpt-oss-20b` (`EVALUATION_RESULTS_PHASE8A.json`) completed `40/40` with `reasoning_effort="low"` and transient TPM backoff.
- Daily chat budget admission caps (`CHAT_DAILY_USER_TOKENS`, `CHAT_DAILY_COST_CENTS` in `backend/app/core/resilience.py`) default to `0` (disabled) and should be configured with provider-side billing limits for public deployment.

## 5. Dataset Limitations & Safety Disclaimers
- **12 verified dish-level dataset-limited intents:** `{5, 6, 10, 15, 17, 20, 24, 29, 31, 34, 38, 40}`.
- **Allergen metadata:** Supplementary ingredient-based metadata (`dish_safety_metadata`, 157 rows) strengthens enforcement, **but cannot guarantee medical allergen safety or prevent kitchen cross-contamination**.
- **Simulated delivery & exact pricing:** Order lifecycle progression (`PLACED → ... → DELIVERED`) is simulated server-side; checkout totals equal the sum of authoritative dish prices (no invented delivery fees or GST).

## 6. Browser Voice Capture & Test Warnings
- Physical microphone capture (`MediaRecorder`) and OS speech synthesis depend on browser permissions/hardware; automated Playwright tests verify UI rendering, controls, and security boundaries.
- `pytest` emits upstream deprecation warnings (`asyncio_default_fixture_loop_scope`, Alembic `path_separator`, `streamable_http_client` alias, SQLAlchemy `ARRAY.any()`) with `0` test failures.
- **No separate `*daybreak*` file** was present in the repository; all findings from `TwiggyGenie_Phase8_Independent_Audit.md` and `Final-hardening.patch` are reconciled in `AUDIT_FINDINGS_CLOSURE_MATRIX.md`.
