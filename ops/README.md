# Twiggy Genie operations

## Chat spending and availability

Configure in the deployment secret/configuration store. Recreate the backend and verify effective values without printing credentials.

| Setting | Units and behavior |
|---|---|
| RATE_LIMIT_CHAT_PER_MINUTE | Existing per-user sliding window, default 30. Keep rate limiting enabled. |
| CHAT_DAILY_USER_TOKENS | Prompt plus completion tokens per authenticated user per UTC day. |
| CHAT_DAILY_COST_CENTS | Estimated USD cents per UTC day across all users and providers in this database. |

Both daily limits default to zero (disabled). Set positive integers from approved traffic and cost targets before launch. For example, 500 means five US dollars for the cost setting. At or above a limit the next chat stream request returns 429 with Retry-After until UTC midnight. Existing request rate limits can also return 429.

The admission check uses committed agent_usage_records. Pending calls, concurrent streams, deleted records and missing or delayed provider usage can affect totals. Configure separate provider-side spending controls or quotas and billing alerts for every provider, including fallback keys. Compare provider bills to recorded usage daily. A provider quota remains necessary when a strict ceiling is required.

Route chat_budget warnings at 80 percent to the service owner and 100 percent to on-call. Deduplicate by environment, UTC date and threshold. Events repeat on subsequent requests and need traffic to fire. Check provider usage before raising limits. Load test the daily aggregate on production-sized data and monitor database latency.

## Security events

Collect INFO and WARNING records from uvicorn.error. Count security_event by action and status. Alert on sustained increases in 401, 403 and 429 against baseline. Verify signup, login, refresh and logout outcomes. Events use random IDs and omit identities, request headers, URLs and bodies. They supplement existing database audits. Uvicorn access logs keep status and replace address and request fields. Review proxy, exception, SDK and frontend logging separately. Restrict access and apply the approved retention policy.

## Backups and recovery

1. On an isolated Linux backup worker install Bash, flock and PostgreSQL 16 tools. Use an unprivileged twiggybackup account, an encrypted 0700 directory at /srv/twiggy/backups and a root-owned script at /opt/twiggy/ops/backup.sh. Allow space for a dump plus a temporary restored cluster. Keep the absolute directory short and free of spaces.
2. Configure twiggy_backup in that account's .pg_service.conf with the source database, TLS verification and a dedicated backup user with read access to all required schemas, tables and sequences. Protect .pgpass with mode 0600. Keep credentials out of cron. Back up roles, grants and server configuration separately. Only restore archives from a trusted source.
3. Run the script manually as the backup account with the environment in backup.cron. Check for backup_verified and a private custom-format dump. Each run restores into a temporary socket-only cluster and checks migration metadata and core tables before publishing. No production restore is performed.
4. Install backup.cron as a root-owned 0644 file under /etc/cron.d on a UTC host. Capture cron failures and alert if no verified backup arrives for 26 hours. Replicate completed dumps to encrypted immutable off-host storage. Define retention and monitor free space. The job never expires published backups.
5. Monthly, recover an off-host copy to an empty isolated database. Restore roles and approved grants, verify row counts, migration revision, authentication and sample orders. Record recovery point and elapsed time against approved objectives. Require operator approval before any production cutover.

## Credential rotation

Record owner, change window, credential identifier and rollback deadline. Never record secret values. Rotate immediately on suspected exposure.

- Provider keys. Issue a replacement with the approved quota, update the secret store, restart consumers, verify a low-cost request and revoke the old key. Test fallback separately.
- JWT signing key. Plan forced sign-in because the application uses one key. Coordinate all replicas and token issuers, deploy the new secret together, invalidate affected sessions, verify new login and rejection of old tokens.
- Database credentials. Pause writers and scheduled jobs. Change the role password in PostgreSQL and the matching secret together. With P1, update TG_API_PASSWORD and TG_SEED_PASSWORD separately and rerun grants before restarting consumers. Changing POSTGRES_PASSWORD alone does not rotate an initialized cluster. Test API access, seed permissions and the backup account independently.
- Confirm old access is revoked and monitor errors. For a failed planned rotation use the approved previous version only if uncompromised. During an incident issue another fresh credential instead.
