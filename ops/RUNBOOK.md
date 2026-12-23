# Twiggy Genie — Production Runbook (Monitoring, Alerts & Rollback)

Companion to [`ops/README.md`](README.md), [`ops/backup.sh`](backup.sh), and [`ops/Caddyfile`](Caddyfile).

## 1. Health Endpoints & Monitoring Checks

| Endpoint | Expected | Interval | Alert Condition |
|---|---|---|---|
| `GET https://<api>/health/live` | `200 OK` | 30s | 2 consecutive failures |
| `GET https://<api>/health/ready` | `200 OK` (DB reachable) | 30s | 2 consecutive failures |
| `GET https://<api>/health/mcp` | `200 OK` (sanitized metrics, 0 PII/tokens) | 60s | Error rate > 5% or p95 tool latency > 2s |
| `GET https://<app>/` | `200 OK` | 60s | Non-200/3xx or TLS expiry < 14 days |
| `POST https://<api>/mcp` (no auth) | `401 Unauthorized` | 5m | Any status other than `401` |

## 2. Log & Metric Alerts
- Collect structured logs from `uvicorn.error` (`security_event`, `chat_budget`) and redacted status-only access logs (`uvicorn.access`).
- Alert **warning** on `chat_budget threshold_pct=80` and **critical** on `threshold_pct=100`.
- Alert on sustained spikes of `401`, `403`, or `429` responses relative to baseline.
- Alert if no verified backup log line (`backup_verified`) is recorded within **26 hours**.

## 3. Rollback Procedures

### A. Frontend / Backend Application Rollback (No Schema Change)
1. Identify the last approved image digest / Git commit SHA recorded in the release log.
2. Re-deploy the pinned prior image digest on the hosting platform (or `git checkout <prev-sha> && docker compose up -d --no-build --force-recreate backend frontend`).
3. Run `python3 scripts/verify_deployment.py --base-url https://<api>` and verify frontend login, cart, and logout.

### B. Database Schema Rollback / Restore
1. Pause incoming traffic (`maintenance` page or stop `backend`) and pause scheduled cron jobs.
2. **Never delete production volumes (`docker compose down -v` is forbidden on production).**
3. For additive migrations (`f6c2d4e8a109`, `e5b1c3d7f905`), prefer restoring the pre-deploy verified `pg_dump -Fc` backup into a **new isolated database** and switching `DATABASE_URL` after verifying row counts (`alembic_version`, `restaurants=120`, `dishes=3000`, `users`, `orders`).
4. Re-apply `scripts/runtime_grants.sql` with `TG_API_PASSWORD` / `TG_SEED_PASSWORD` from the secret manager if roles were recreated.
5. Restart `backend` and verify `/health/ready`, `/mcp` auth gate (`401`), and `scripts/verify_deployment.py`.

## 4. Incident Severity Quick Guide
- **SEV-1 (safety bypass, secret leak, unauthorized checkout):** Immediately pause `backend`, rotate compromised secrets (`ops/README.md`), inspect `audit_logs`, and escalate before reopening traffic.
- **SEV-2 (LLM provider outage / 429 exhaustion):** Verify `GEMINI_API_KEY` fallback or switch `DEFAULT_LLM_PROVIDER=gemini`; core catalog, cart, and MCP deterministic guardrails stay available.
