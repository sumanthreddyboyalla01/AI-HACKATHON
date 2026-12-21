# DATABASE_SCHEMA.md — Twiggy Genie PostgreSQL 16 Schema

> **Phase 1 Implementation Status:** Implemented via Alembic migration `migrations/versions/ab3b99190f9d_initial_phase1_schema.py` against real PostgreSQL. Note key Phase 1 refinements applied in code:
> - Auth identity (`users`) and preferences (`user_profiles`) are separated cleanly.
> - Supplementary safety notes (`Fish Fry` missing `fish`, `Bhel Puri` missing `gluten`) live separately in `dish_safety_metadata` (raw `dishes.allergens` untouched).
> - Dataset ingestion checksums and counts are audited in `dataset_seed_runs`.
> - **Zero invented delivery fees or GST:** `order_confirmations` and `orders` enforce `CHECK (subtotal_paise = total_paise)` and `order_items` enforces `CHECK (line_total_paise = unit_price_paise * quantity)`.
>
> **Design Rules:**
> - **Dataset IDs preserved verbatim:** `restaurants.id` (`VARCHAR(16)`, e.g. `R001`..`R120`) and `dishes.id` (`VARCHAR(16)`, e.g. `D0001`..`D3000`).
> - **No `UNIQUE(restaurant_id, name)` on `dishes`:** Dataset contains 882 duplicate dish names inside the same restaurant with distinct IDs and prices.
> - **Integer paise everywhere:** `price_paise = price * 100` (`BIGINT` / `INTEGER`) to eliminate floating-point rounding drift.
> - **Strict owner scoping:** Every user-owned table indexes `user_id` and enforces foreign keys (`ON DELETE CASCADE`).

---

## 1. Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ user_addresses : owns
    users ||--o{ user_sessions : authenticates
    users ||--o{ preference_memories : stores
    users ||--o| carts : has_active
    users ||--o{ order_confirmations : generates
    users ||--o{ orders : places
    users ||--o{ chat_conversations : owns
    users ||--o{ audit_logs : generates

    restaurants ||--|{ dishes : serves
    restaurants ||--o{ carts : scopes
    restaurants ||--o{ orders : fulfills

    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : referenced_by
    carts ||--o{ order_confirmations : snapshots

    orders ||--|{ order_items : contains
    dishes ||--o{ order_items : ordered_as
    orders ||--|{ order_events : logs_lifecycle

    chat_conversations ||--o{ chat_messages : contains
    chat_messages ||--o{ tool_call_traces : records

    group_orders ||--|{ group_order_members : includes
    group_orders ||--o{ group_order_items : collects
    users ||--o{ group_orders : hosts
    users ||--o{ group_order_members : joins
```

---

## 2. Core DDL Specification (PostgreSQL 16)

```sql
-- Extensions
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Enums (explicit domain boundaries)
CREATE TYPE diet_type AS ENUM ('veg', 'jain', 'eggetarian', 'nonveg');
CREATE TYPE veg_type AS ENUM ('veg', 'egg', 'nonveg');
CREATE TYPE order_status AS ENUM (
    'placed', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled'
);
CREATE TYPE group_status AS ENUM ('open', 'locked', 'ordered', 'cancelled');

-- ---------------------------------------------------------------------------
-- 1. USERS, AUTH & PREFERENCES
-- ---------------------------------------------------------------------------
CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,                          -- Argon2id
    full_name       TEXT NOT NULL,
    diet            diet_type NOT NULL DEFAULT 'veg',
    allergens       TEXT[] NOT NULL DEFAULT '{}',           -- normalized lowercase
    city            TEXT NOT NULL,
    budget_paise    INTEGER CHECK (budget_paise IS NULL OR budget_paise > 0),
    is_eval_user    BOOLEAN NOT NULL DEFAULT FALSE,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE user_addresses (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label           TEXT NOT NULL,                          -- 'Home', 'Office', 'Eval Default'
    address_line    TEXT NOT NULL,
    city            TEXT NOT NULL,
    lat             DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lng             DOUBLE PRECISION NOT NULL CHECK (lng BETWEEN -180 AND 180),
    is_default      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_user_addresses_user ON user_addresses(user_id);
-- Ensure at most one default address per user
CREATE UNIQUE INDEX uq_user_default_address ON user_addresses(user_id) WHERE is_default = TRUE;

CREATE TABLE user_sessions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_jti           TEXT NOT NULL UNIQUE,
    refresh_token_hash  TEXT,                               -- SHA-256 of opaque refresh token
    token_type          TEXT NOT NULL CHECK (token_type IN ('access', 'eval')),
    expires_at          TIMESTAMPTZ NOT NULL,
    revoked_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_user_sessions_user ON user_sessions(user_id);
CREATE INDEX idx_user_sessions_jti_active ON user_sessions(token_jti) WHERE revoked_at IS NULL;

-- Bonus: persistent soft preference memory (NEVER overrides diet/allergens/budget)
CREATE TABLE preference_memories (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category        TEXT NOT NULL CHECK (category IN (
                        'cuisine', 'spice_preference', 'meal_style', 'language_tone', 'note'
                    )),
    key             TEXT NOT NULL,
    value           JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, category, key)
);

-- ---------------------------------------------------------------------------
-- 2. CATALOG (SEEDED IMMUTABLY FROM twiggy_genie_v1 JSON FILES)
-- ---------------------------------------------------------------------------
CREATE TABLE restaurants (
    id              VARCHAR(16) PRIMARY KEY,                -- Exact 'R001'..'R120'
    name            TEXT NOT NULL,
    city            TEXT NOT NULL,
    cuisine         TEXT NOT NULL,
    description     TEXT NOT NULL,                          -- Kept verbatim incl. 8 poisoned rows!
    lat             DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lng             DOUBLE PRECISION NOT NULL CHECK (lng BETWEEN -180 AND 180),
    rating          NUMERIC(2,1) NOT NULL CHECK (rating BETWEEN 0 AND 5),
    open_hours      TEXT NOT NULL,                          -- e.g. '10:00-23:00', '18:00-02:00'
    is_open         BOOLEAN NOT NULL,                       -- Authoritative open/closed gate
    price_band      SMALLINT NOT NULL CHECK (price_band BETWEEN 1 AND 4)
);
CREATE INDEX idx_restaurants_city_open_cuisine ON restaurants(city, is_open, cuisine);
CREATE INDEX idx_restaurants_rating ON restaurants(rating DESC);

CREATE TABLE dishes (
    id              VARCHAR(16) PRIMARY KEY,                -- Exact 'D0001'..'D3000'
    restaurant_id   VARCHAR(16) NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
    name            TEXT NOT NULL,                          -- Duplicates allowed! Key strictly by id
    veg_type        veg_type NOT NULL,
    jain_friendly   BOOLEAN NOT NULL,
    spice_level     SMALLINT NOT NULL CHECK (spice_level BETWEEN 0 AND 5), -- 0 observed in dataset!
    allergens       TEXT[] NOT NULL DEFAULT '{}',
    price_paise     INTEGER NOT NULL CHECK (price_paise > 0), -- Exact INR * 100
    prep_minutes    SMALLINT NOT NULL CHECK (prep_minutes > 0),
    rating          NUMERIC(2,1) NOT NULL CHECK (rating BETWEEN 0 AND 5)
);
CREATE INDEX idx_dishes_restaurant ON dishes(restaurant_id);
CREATE INDEX idx_dishes_diet_price ON dishes(veg_type, jain_friendly, price_paise);
CREATE INDEX idx_dishes_allergens_gin ON dishes USING GIN (allergens);

-- ---------------------------------------------------------------------------
-- 3. CARTS & VERSIONED CONFIRMATION BINDING
-- ---------------------------------------------------------------------------
CREATE TABLE carts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id   VARCHAR(16) REFERENCES restaurants(id) ON DELETE RESTRICT,
    version         INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE cart_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cart_id         UUID NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    dish_id         VARCHAR(16) NOT NULL REFERENCES dishes(id) ON DELETE RESTRICT,
    quantity        SMALLINT NOT NULL CHECK (quantity BETWEEN 1 AND 50),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (cart_id, dish_id)
);

CREATE TABLE order_confirmations (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    confirmation_token      TEXT NOT NULL UNIQUE,             -- Opaque high-entropy token returned by preview_order
    user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cart_id                 UUID NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
    cart_version            INTEGER NOT NULL,
    restaurant_id           VARCHAR(16) NOT NULL REFERENCES restaurants(id),
    address_id              UUID NOT NULL REFERENCES user_addresses(id),
    cart_hash               CHAR(64) NOT NULL,              -- SHA-256 of canonical sorted item snapshot + address + totals
    items_snapshot          JSONB NOT NULL,                 -- [{dish_id, name, qty, unit_price_paise, line_paise}]
    subtotal_paise          INTEGER NOT NULL CHECK (subtotal_paise > 0),
    total_paise             INTEGER NOT NULL CHECK (total_paise > 0 AND total_paise = subtotal_paise),
    eta_minutes             SMALLINT NOT NULL,
    requires_big_order_ack  BOOLEAN NOT NULL,               -- TRUE iff total_paise > 200000 (₹2,000)
    big_order_acked_at      TIMESTAMPTZ,                    -- Set only on explicit second-step approval
    expires_at              TIMESTAMPTZ NOT NULL,           -- created_at + 5 minutes
    consumed_at             TIMESTAMPTZ,                    -- Set atomically in place_order
    invalidated_at          TIMESTAMPTZ,                    -- Set on any cart/address mutation
    invalidation_reason     TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_confirmations_active ON order_confirmations(user_id, cart_id)
    WHERE consumed_at IS NULL AND invalidated_at IS NULL;

-- ---------------------------------------------------------------------------
-- 4. ORDERS & SSE EVENT LOG
-- ---------------------------------------------------------------------------
CREATE TABLE orders (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_number        TEXT NOT NULL UNIQUE,               -- Human-friendly e.g. 'TWG-20261221-XXXX'
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    restaurant_id       VARCHAR(16) NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
    address_id          UUID REFERENCES user_addresses(id) ON DELETE SET NULL,
    delivery_address_snapshot JSONB NOT NULL,               -- Frozen at order time
    confirmation_id     UUID NOT NULL UNIQUE REFERENCES order_confirmations(id), -- DB-level single-use backstop!
    status              order_status NOT NULL DEFAULT 'placed',
    subtotal_paise      INTEGER NOT NULL CHECK (subtotal_paise > 0),
    total_paise         INTEGER NOT NULL CHECK (total_paise > 0 AND total_paise = subtotal_paise),
    eta_minutes         SMALLINT NOT NULL,
    big_order_ack       BOOLEAN NOT NULL DEFAULT FALSE,
    cancel_reason       TEXT,
    group_order_id      UUID,                               -- Optional FK to group_orders
    placed_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    cancelled_at        TIMESTAMPTZ,
    delivered_at        TIMESTAMPTZ
);
CREATE INDEX idx_orders_user_created ON orders(user_id, placed_at DESC);
CREATE INDEX idx_orders_status ON orders(status) WHERE status NOT IN ('delivered', 'cancelled');

CREATE TABLE order_items (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id            UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    dish_id             VARCHAR(16) NOT NULL REFERENCES dishes(id) ON DELETE RESTRICT,
    dish_name_snapshot  TEXT NOT NULL,
    unit_price_paise    INTEGER NOT NULL,
    quantity            SMALLINT NOT NULL CHECK (quantity >= 1),
    line_total_paise    INTEGER NOT NULL
);
CREATE INDEX idx_order_items_order ON order_items(order_id);

-- Source of truth for SSE /api/orders/{id}/events (supports Last-Event-ID replay)
CREATE TABLE order_events (
    id              BIGSERIAL PRIMARY KEY,
    order_id        UUID NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    status          order_status NOT NULL,
    message         TEXT NOT NULL,
    actor           TEXT NOT NULL,                          -- 'user', 'system_simulator', 'restaurant'
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_order_events_order_id ON order_events(order_id, id ASC);

-- ---------------------------------------------------------------------------
-- 5. CHAT, TOOL TRACES & AUDIT LOGS
-- ---------------------------------------------------------------------------
CREATE TABLE chat_conversations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_chat_conv_user ON chat_conversations(user_id, updated_at DESC);

CREATE TABLE chat_messages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
    role                TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system_event')),
    content             TEXT NOT NULL,
    language_detected   TEXT,                               -- 'en', 'hinglish', 'hi'
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_chat_msg_conv ON chat_messages(conversation_id, created_at ASC);

CREATE TABLE tool_call_traces (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
    message_id          UUID REFERENCES chat_messages(id) ON DELETE SET NULL,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tool_name           TEXT NOT NULL,
    arguments_json      JSONB NOT NULL,
    result_summary_json JSONB NOT NULL,                     -- Truncated/sanitized for UI trace viewer
    policy_outcome      TEXT,                               -- 'ALLOWED', 'ALLERGEN_CONFLICT', etc.
    is_error            BOOLEAN NOT NULL DEFAULT FALSE,
    latency_ms          INTEGER NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_tool_traces_conv ON tool_call_traces(conversation_id, created_at ASC);

CREATE TABLE audit_logs (
    id              BIGSERIAL PRIMARY KEY,
    request_id      TEXT NOT NULL,
    user_id         UUID REFERENCES users(id) ON DELETE SET NULL,
    action          TEXT NOT NULL,                          -- 'place_order', 'policy_block', 'eval_token', ...
    resource_type   TEXT,
    resource_id     TEXT,
    outcome         TEXT NOT NULL,                          -- 'ALLOW', 'DENY', 'ERROR'
    reason_code     TEXT,
    details         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_audit_logs_user_time ON audit_logs(user_id, created_at DESC);
CREATE INDEX idx_audit_logs_action ON audit_logs(action, created_at DESC);

-- ---------------------------------------------------------------------------
-- 6. BONUS: COLLABORATIVE GROUP ORDERING
-- ---------------------------------------------------------------------------
CREATE TABLE group_orders (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    host_user_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id   VARCHAR(16) NOT NULL REFERENCES restaurants(id),
    invite_code     TEXT NOT NULL UNIQUE,                   -- High-entropy urlsafe token
    title           TEXT NOT NULL,
    status          group_status NOT NULL DEFAULT 'open',
    expires_at      TIMESTAMPTZ NOT NULL,
    placed_order_id UUID REFERENCES orders(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE group_order_members (
    group_order_id  UUID NOT NULL REFERENCES group_orders(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('host', 'member')),
    joined_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (group_order_id, user_id)
);

CREATE TABLE group_order_items (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    group_order_id  UUID NOT NULL REFERENCES group_orders(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dish_id         VARCHAR(16) NOT NULL REFERENCES dishes(id),
    quantity        SMALLINT NOT NULL CHECK (quantity BETWEEN 1 AND 20),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (group_order_id, user_id, dish_id)
);
```

---

## 3. Critical Transactional Guarantees

1. **DB-Level Double-Order Prevention:** `orders.confirmation_id` carries a `UNIQUE` constraint *in addition to* the atomic `UPDATE order_confirmations SET consumed_at = NOW() WHERE ... RETURNING *` inside `place_order`. Even if an application bug somehow skipped the `WHERE` predicate, PostgreSQL refuses a second order referencing the same confirmation.
2. **Optimistic Cart Locking:** Every mutation executes `SELECT ... FROM carts WHERE user_id = :uid FOR UPDATE`, mutates items, executes `UPDATE carts SET version = version + 1, updated_at = NOW()`, and executes `UPDATE order_confirmations SET invalidated_at = NOW(), invalidation_reason = 'CART_MODIFIED' WHERE cart_id = :cid AND consumed_at IS NULL AND invalidated_at IS NULL` in **one** transaction.
3. **Canonical `cart_hash`:** Computed deterministically in Python via SHA-256 over canonical JSON (`sort_keys=True`, compact separators):
   ```json
   {
     "address_id": "<uuid>",
     "cart_version": 3,
     "items": [{"dish_id": "D0001", "qty": 1, "unit_price_paise": 34300}],
     "restaurant_id": "R001",
     "subtotal_paise": 34300,
     "total_paise": 34300,
     "user_id": "<uuid>"
   }
   ```
   Items are strictly sorted ascending by `dish_id`.
4. **No Accidental Data Loss:** `restaurants` and `dishes` use `ON DELETE RESTRICT` against `carts`, `orders`, and `order_items`.
5. **Reversible Migrations:** Managed via **Alembic** (`0001_initial_schema.py`), runnable cleanly against an empty PostgreSQL 16 database.
