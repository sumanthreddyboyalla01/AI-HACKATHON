# Twiggy Genie — Phase 9A Production Deployment Readiness Report

- **Base Commit:** `2cf04ae` (Phase 8B final verified state on branch `fix/phase8a-audit-remediation`)
- **Status:** **READY FOR STAGING / PRODUCTION APPROVAL — STOPPED BEFORE PUBLIC DEPLOYMENT**
- **Paid Services:** **None purchased.** All blueprints and configurations are declarative templates only.

---

## 1. Production Architecture & Security Hardening

| Layer | Configuration | Security Controls |
|---|---|---|
| **Next.js Frontend** | Standalone `next@15.5.31` on `Node 22` (`frontend/Dockerfile`, `render.yaml`) | UID `10001`, read-only FS, `cap_drop: ALL`, `HttpOnly` + `SameSite=Lax` + `Secure` cookies (`ALLOW_HTTP_COOKIES=false`), double-submit CSRF, HSTS, tightened `font-src 'self'` (self-hosted WOFF2), `microphone=(self)` for Voice Ordering |
| **FastAPI Backend & `/mcp`** | `Python 3.12` (`backend/Dockerfile`, `render.yaml`) | Fail-fast `Settings.enforce_production_safety` (`APP_ENV=production` rejects `DEBUG=true`, `RATE_LIMIT_ENABLED=false`, wildcard `*` CORS, and non-`https://` origins), HSTS, `TransportSecuritySettings` DNS-rebinding/Origin protection, `X-Forwarded-For` restricted to `TRUSTED_PROXY_IPS`, rate limits (`auth=20/m`, `eval=120/m`, `chat=30/m`), daily LLM token/cost admission checks (`resilience.py`) |
| **PostgreSQL 16** | `postgres:16-alpine3.24` (`postgres/Dockerfile`, managed PG 16 in `render.yaml`) | Least-privilege split roles (`tg_api` runtime vs `tg_seed` seeding, `catalog_locks` `SECURITY DEFINER` helpers at revision `f6c2d4e8a109`), private network / loopback-only binding, TLS (`ssl=require`) in production template |
| **HTTPS / Reverse Proxy** | Managed TLS on Render **or** [`ops/Caddyfile`](ops/Caddyfile) for VPS | Automatic TLS certificates, HSTS (`max-age=31536000; includeSubDomains`), `flush_interval -1` for live SSE (`/api/chat/stream`, `/api/orders/{id}/events`, `/api/groups/{id}/events`, `/mcp`) |
| **Secrets Management** | [`.env.production.example`](.env.production.example) (placeholders only) | Zero hardcoded defaults; rotate procedures in [`ops/README.md`](ops/README.md); all secrets injected via hosting secret manager / GitHub Environment secrets |

---

## 2. CI/CD Pipeline Gates (`.github/workflows/ci.yml`)

1. **`build-security`:** Secret scan (`trivy fs`), container builds for `backend`, `postgres`, and `frontend`, and `HIGH,CRITICAL` image vulnerability gates (`trivy image`).
2. **`frontend`:** `npm ci`, `tsc --noEmit`, `npm run lint` (ESLint `10.17.0`, added in Phase 9A), `npm test` (`6/6`), `npm run build`, and `npm audit --audit-level=high`.
3. **`backend-phase1`:** Python `3.12` + PostgreSQL `16`, `ruff check`, `ruff format --check`, Alembic migrations, idempotent double seed, full `pytest` suite (`152` + Phase 9A config tests), and `pip-audit`.
4. **`docker-compose-parity`:** Boots hardened Compose stack, verifies `tg_api`/`tg_seed` privilege boundaries, waits on `/health/ready`, verifies unauthenticated `/mcp` `401`, starts `frontend`, and runs **`scripts/verify_deployment.py --base-url http://127.0.0.1:8000`** (testing `POST /api/eval/token`, all 8 mandatory MCP tools + `outputSchema`, forged `Origin` `403`, and invalid `place_order` rejection!).
5. **`deploy-production` (manual gate):** Runs **only** on `workflow_dispatch` with `approve_deploy=yes` inside protected GitHub Environment `production`, requiring all 4 CI jobs to pass and a configured `DEPLOY_HOOK_URL` secret (never auto-deploys).

---

## 3. Backups, Health Monitoring & Rollback

- **Backups:** [`ops/backup.sh`](ops/backup.sh) + [`ops/backup.cron`](ops/backup.cron) — private `pg_dump -Fc` with automated restore verification into a temporary socket-only cluster before publishing; operator setup & monthly restore drills documented in [`ops/README.md`](ops/README.md).
- **Monitoring & Alerts:** [`ops/RUNBOOK.md`](ops/RUNBOOK.md) covers `/health/live`, `/health/ready`, `/health/mcp`, unauthenticated `/mcp` `401` canary, `security_event` & `chat_budget` (`80%` / `100%`) alerts, and 26-hour backup freshness alert.
- **Rollback:** Image-digest rollback and non-destructive DB restore procedures documented in [`ops/RUNBOOK.md`](ops/RUNBOOK.md).

---

## 4. Mandatory Evaluator Contract Preservation

All competition evaluator requirements remain verified intact and covered by [`scripts/verify_deployment.py`](scripts/verify_deployment.py):
- `POST /api/eval/token` (fresh isolated account, all 4 diets, zero extra API key required)
- Exact `/mcp` Streamable HTTP endpoint (no 307 redirect)
- All **8 mandatory MCP tools** (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) + 7 supporting tools, each with typed Draft 2020-12 `outputSchema`
- Per-user Bearer JWT authentication & session revocation on every request
- Single-use, cart/policy/ETA-bound confirmation flow + explicit budget override & `>₹2,000` acknowledgement gates
- All bonus features preserved (Voice STT/TTS, Hinglish, collaborative group ordering, Open-Meteo weather, time-aware meal slots, preference memory, streaming traces, live SSE tracking).

---

## 5. Suitable Hosting Options & Anticipated Monthly Costs

> **No paid services have been purchased or provisioned.** Estimates reflect public baseline list pricing and exclude optional domain registration (`~$10–15/yr`) and paid LLM usage beyond free tiers:

| Platform Option | Stack Fit | Baseline Plan | Estimated Monthly Cost (USD) | Notes |
|---|---|---|---|---|
| **Render (Blueprint provided: [`render.yaml`](render.yaml))** | Native Docker Compose-equivalent (`backend` + `frontend` + managed PG 16) | 2× Starter Web (`$7` ea) + Basic-256MB PG 16 (`$6–7`) | **~$20–21 / mo** | Fastest managed setup, automatic TLS, private DB network, `preDeployCommand` migrations. |
| **Fly.io** | Containerized `backend` + `frontend` + Fly Postgres | 2× `shared-cpu-1x` 512MB (`~$3–5` ea) + small PG volume (`~$2–5`) | **~$10–15 / mo** | Low-latency Mumbai (`bom`) / Singapore (`sin`) regions; requires manual Postgres ops. |
| **Self-Hosted VPS (`docker-compose.yml` + [`ops/Caddyfile`](ops/Caddyfile))** | Exact verified 6-service Compose topology + Caddy TLS + `ops/backup.sh` | 2 vCPU / 4 GB RAM Linux VPS (e.g., Hetzner / DigitalOcean) | **~$5–12 / mo** | Lowest cost & full control; operator manages OS patching, backups, and uptime. |
| **Free Evaluation / Demo Tier (Limited)** | Render Free Web (sleeps on idle) + Neon/Supabase Free PG 16 | Free tiers | **$0 / mo** | Not recommended for production judging due to cold starts and idle connection limits. |

**LLM API Costs:** Observed live 40-intent evaluation cost on Groq was `` `$0.060942` `` (`openai/gpt-oss-120b`) and `` `$0.015962` `` (`openai/gpt-oss-20b`).

---

## 6. Reconciliation Against Base Commit `2cf04ae` & Audit Findings

- **Note on "Daybreak":** As documented in Phase 8B, no separate `*daybreak*` file was present in the repository. All **17** findings from `TwiggyGenie_Phase8_Independent_Audit.md` (`TG-01`–`TG-17`), the consolidated Defense Factory `Final-hardening.patch` (`DF-P0/P1/P2`), and all **7** Phase 8B correctness hardenings (`P8B-01`–`P8B-07`) remain verified on commit `2cf04ae` in [`AUDIT_FINDINGS_CLOSURE_MATRIX.md`](AUDIT_FINDINGS_CLOSURE_MATRIX.md) (16 closed, 1 documented safety tradeoff `TG-16`).
- **Pre-existing closure evidence preserved:** `EVALUATION_RESULTS.json` (Phase 7), `EVALUATION_RESULTS_PHASE8A.json` (Phase 8A), `FINAL_EVALUATION_RESULTS.json` (Phase 8B: `40/40` on `openai/gpt-oss-120b`, PG `16.16`), `MCP_ADVERSARIAL_RESULTS.json` (`15/15`), `eval/reports/pytest_phase8a.xml`, and `TwiggyGenie_Phase8B_Source.zip`.

---

## 7. Verification Executed for Phase 9A & Stop Gate

- Local `pytest tests/test_phase9a_production_config.py` + `ruff check` / `ruff format --check` + `scripts/verify_deployment.py --help` + YAML syntax validation + `frontend` `typecheck` / `lint` / `build` (results recorded in session summary).
- **STOP GATE:** No public deployment executed, no cloud resources created, and no paid services purchased. Awaiting explicit approval and target hosting selection before Phase 9B rollout.
