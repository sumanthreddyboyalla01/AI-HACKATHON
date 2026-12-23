-- Dedicated Compose cluster only. Role names are cluster-wide.
\getenv api TG_API_PASSWORD
\getenv seed TG_SEED_PASSWORD
BEGIN;
SET LOCAL search_path = pg_catalog;
SELECT 'CREATE ROLE tg_api' WHERE NOT EXISTS
  (SELECT FROM pg_roles WHERE rolname = 'tg_api') \gexec
SELECT 'CREATE ROLE tg_seed' WHERE NOT EXISTS
  (SELECT FROM pg_roles WHERE rolname = 'tg_seed') \gexec
DO $$
BEGIN
  IF EXISTS (SELECT FROM pg_roles r WHERE rolname IN ('tg_api','tg_seed')
     AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
       OR EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
       OR EXISTS (SELECT FROM pg_database WHERE datdba = r.oid))) THEN
    RAISE EXCEPTION 'Unexpected privileged Compose role';
  END IF;
END $$;
ALTER ROLE tg_api LOGIN NOINHERIT PASSWORD :'api';
ALTER ROLE tg_seed LOGIN NOINHERIT PASSWORD :'seed';
REVOKE CREATE ON SCHEMA public FROM PUBLIC, tg_api, tg_seed;
GRANT USAGE ON SCHEMA public TO tg_api, tg_seed;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM tg_api, tg_seed;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM tg_api, tg_seed;
SET LOCAL search_path = public;
-- Reassert the function ACLs even after a restore without privileges.
REVOKE ALL ON FUNCTION public.lock_checkout_restaurant(text),
  public.lock_checkout_dishes(text[]) FROM PUBLIC, tg_seed;
GRANT EXECUTE ON FUNCTION public.lock_checkout_restaurant(text),
  public.lock_checkout_dishes(text[]) TO tg_api;
GRANT SELECT ON restaurants, dishes, dish_safety_metadata, dataset_seed_runs TO tg_api;
GRANT SELECT, INSERT, UPDATE ON restaurants, dishes, dish_safety_metadata TO tg_seed;
GRANT SELECT, INSERT ON dataset_seed_runs TO tg_seed;
GRANT SELECT, INSERT ON audit_logs TO tg_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON
  users, user_profiles, user_addresses, user_sessions, carts, cart_items,
  order_confirmations, orders, order_items, order_events, conversations,
  conversation_messages, tool_call_traces, agent_usage_records, agent_client_requests,
  group_sessions, group_participants, group_cart_items, group_events TO tg_api;
SELECT format('GRANT USAGE ON SEQUENCE %s TO %I', seq,
              CASE WHEN relname IN ('restaurants','dishes','dish_safety_metadata','dataset_seed_runs')
                   THEN 'tg_seed' ELSE 'tg_api' END)
FROM (
  SELECT c.relname, pg_get_serial_sequence(c.oid::regclass::text, a.attname) AS seq
  FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
  WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
    AND a.attnum > 0 AND NOT a.attisdropped
    AND (has_table_privilege('tg_api', c.oid, 'INSERT')
      OR has_table_privilege('tg_seed', c.oid, 'INSERT'))
) owned WHERE seq IS NOT NULL \gexec
COMMIT;
