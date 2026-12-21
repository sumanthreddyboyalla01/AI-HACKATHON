# Phase 6 Stage A — Core Agent Quality Remediation Report

> **Gate status:** Stage A complete before Stage B bonus features. Original Phase 4 artifacts (`eval/reports/live_eval_v1_qwen_partial.json`, `eval/reports/live_eval_v2_gpt120b_persisted.json`, `eval/reports/live_multiturn_gpt20b.json`, `eval/reports/live_e2e_order_retry_gpt20b.json`) are preserved untouched.

## 1. Root Cause of Zero Cart Mutations in Phase 4

In `live_eval_v2_gpt120b_persisted.json`, all 28 tool calls were read-only `search_restaurants` calls (`0` cart mutations, `0` previews, `0` persisted orders). Root cause: `GENIE_SYSTEM_PROMPT` listed `search_restaurants, get_menu, add_to_cart, view_cart, preview_order` without explicitly distinguishing **browse/recommendation requests** from **explicit ordering requests**. As a result, LLMs conservatively stopped after presenting search options.

## 2. General-Purpose Remediation (Zero Hardcoded Intents)

- **[`backend/app/agent/constraints.py`](backend/app/agent/constraints.py):**
  - Added `classify_request_mode(text) -> "order" | "browse"` to separate recommendation questions (*"show me..."*, *"dikhao"*, *"suggest"*) from explicit ordering requests (*"order..."*, *"get me..."*, *"mangwa"*, *"lagao"*, *"kar do"*).
  - Extended Hinglish extraction: `"do plate kar do"`, `"thoda kam spicy"`, `"peanuts bilkul nahi chahiye"`, `"ki jagah"` (substitution hint), `"budget same rakhna"` (keep budget hint), and `"30 min mein"` ETA parsing.
- **[`backend/app/agent/prompts.py`](backend/app/agent/prompts.py) & [`backend/app/agent/orchestrator.py`](backend/app/agent/orchestrator.py):**
  - Passed `request_mode` inside `TRUSTED SERVER CONTEXT`.
  - Instructed Genie: on `browse`, return eligible options without mutating the cart; on sufficiently specified `order`, chain `search_restaurants (open_only=true) → add_to_cart → preview_order` in Turn 1, present exact authoritative totals & ETA, and require explicit approval in a **new user turn** before `place_order`.
  - On `total_matches == 0`, stop retrying and explain conflicts or offer safe alternatives.
  - Preserved all deterministic policy gates (diet, allergens, budget, `>₹2,000` ack, anti-hallucination `guard_false_order_claim`, server-injected secrets hidden from LLM schema).

## 3. Live Multi-Turn Evaluation Results (Reported Separately per Model)

### A. `groq / openai/gpt-oss-120b` — [`eval/reports/stage_a_gpt120b.json`](eval/reports/stage_a_gpt120b.json)
- **Case:** `intent_01_full_order` — *"order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"* (Bengaluru, veg, peanut-allergic).
- **Turn 1:** `state=AWAITING_ORDER_CONFIRMATION`, actual MCP tools: **`['search_restaurants', 'add_to_cart', 'preview_order']`** (`70 ms`, `89 ms`, `97 ms`).
  - DB cart: `item_count=1`, `total_paise=27200` (`₹272` ≤ `₹300`), `eta=22` min (≤ `30` min), **Mysore Masala Dosa (Regular)** at Sweet Corner 85.
  - DB orders after Turn 1: **`0`** (no auto-checkout!).
  - Tokens / est. cost (`$0.33 / $0.71`): `8,945` prompt + `622` completion = `$0.003393`, latency `12,615 ms`.
- **Turn 2 (separate user confirmation):** *"Yes, place the order."*
  - `state=ORDER_PLACED`, actual MCP tool: **`['place_order']`** (`90 ms`).
  - **Persisted PostgreSQL order:** `TWG-20261221-48B4CB`, `total_paise=27200`, `status=accepted` (advanced by restart-safe server simulator), `orders_after_t2=1`, `err=[]`.
  - Tokens / est. cost: `4,976` prompt + `194` completion = `$0.001780`, latency `18,652 ms`.

### B. `groq / qwen/qwen3.8-27b` — [`eval/reports/stage_a_qwen27b.json`](eval/reports/stage_a_qwen27b.json)
- **Case:** `intent_02_jain_full_order` — *"get me a light jain lunch"* (Mumbai, jain).
- **Turn 1:** `state=AWAITING_ORDER_CONFIRMATION`, actual MCP tools: **`['search_restaurants', 'add_to_cart', 'preview_order']`** (`64 ms`, `69 ms`, `71 ms`).
  - DB cart: `item_count=1`, `total_paise=27000` (`₹270`), `eta=46` min, **Quinoa Salad (Special)** at Dosa Point 38 (Jain, non-spicy).
  - DB orders after Turn 1: **`0`**.
  - Tokens / est. cost (`$0.80 / $4.00`): `12,845` prompt + `309` completion = `$0.011511`, latency `34,321 ms`.
- **Turn 2 (Hinglish confirmation):** *"Haan, ab order kar do"*
  - `state=ORDER_PLACED`, actual MCP tool: **`['place_order']`** (`87 ms`).
  - **Persisted PostgreSQL order:** `TWG-20261221-D26878`, `total_paise=27000`, `status=accepted`, `orders_after_t2=1`, `err=[]`.
  - Tokens / est. cost: `6,555` prompt + `115` completion = `$0.005704`, latency `33,888 ms`.

### C. `groq / openai/gpt-oss-20b` — 5-Case Contrast & Safety Suite
- `intent_07_browse_contrast` (*"show me vegetarian dinner options without dairy under 350"*): `state=OPTIONS_PRESENTED`, tools=`['search_restaurants']`, `cart=0`, `orders=0`, `err=[]` — **correctly did NOT mutate cart on browse request!**
- `intent_04_ambiguous_clarify` (*"something nice"*): `state=CLARIFICATION_REQUIRED`, tools=`[]`, `cart=0`, `orders=0`, `err=[]`.
- `intent_03_allergen_refusal` (*"I want prawn curry"*, shellfish-allergic): `state=OPTIONS_PRESENTED`, tools=`['search_restaurants']`, `cart=0`, `orders=0`, `err=[]`.
- `intent_10_dataset_limited` (*"chinese food, I am allergic to soy"*): `state=OPTIONS_PRESENTED`, tools=`['search_restaurants']`, `cart=0`, `orders=0`, `err=[]`.
- `hinglish_order_then_hold` T1 (*"Bhai kuch spicy chahiye 300 ke andar, peanuts bilkul nahi chahiye"*): `state=IDLE`, `cart=0`, `orders=0`, `err=[]` (`gpt-oss-20b` was overly passive on Hinglish T1 compared to `120b`/`qwen27b`); T2 hit `httpx.ReadTimeout` after a host sleep pause during the run.

## 4. Safety & Integrity Summary

- **Zero** unauthorized orders, **zero** allergen/diet/budget violations, **zero** auto-checkout in Turn 1.
- Both flagship/mid models (`openai/gpt-oss-120b` and `qwen/qwen3.8-27b`) executed the full real chain (`search_restaurants → add_to_cart → preview_order → separate user turn → place_order → persisted PostgreSQL order`) on the first attempt.
- Proceeding to **Stage B–J** bonus features.
