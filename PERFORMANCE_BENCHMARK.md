# Phase 7 Performance Benchmark Report

> **Source artifact:** [`eval/reports/phase7_perf_benchmark.json`](eval/reports/phase7_perf_benchmark.json)  
> **Executed at:** `2026-12-22T00:59:54Z`  
> **Environment:** Python `3.14.11`, PostgreSQL `18.6` (local loopback `127.0.0.1:5433`), Windows, official Python MCP SDK `mcp==1.30.0` over Streamable HTTP (`/mcp`).  
> **Error handling:** Zero requests excluded; all errors reported verbatim (`errors: []`).

---

## 1. Pure MCP Transport & Tool Latency (Zero LLM Cost)

Measured using external `streamablehttp_client` + `ClientSession`:

| Operation | Samples (`n`) | Mean (ms) | Median (ms) | p95 (ms) | Min (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|
| MCP `initialize` handshake | 5 | **82.3** | **53.5** | **200.1** | 50.7 | 200.1 |
| `search_restaurants` (Bengaluru, `open_only=true`) | 5 | **165.6** | **171.9** | **206.5** | 123.3 | 206.5 |
| `view_cart` | 5 | **74.0** | **69.2** | **98.3** | 55.7 | 98.3 |
| `get_menu` | 5 | **58.5** | **59.4** | **63.4** | 53.2 | 63.4 |
| **5-way concurrent** (`initialize` + `search_restaurants`) | 5 | **970.5** | **1022.2** | **1059.1** | 782.2 | 1059.1 |

---

## 2. Live Streaming Agent Latency (Separate from MCP Latency)

Model: **`groq / openai/gpt-oss-20b`** (`$0.075 / $0.30` per 1M tokens estimate; `4` prompts, **`0` errors**):

| Metric | Samples (`n`) | Mean (ms) | Median (ms) | p95 (ms) | Min (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|
| **TTFE** (time to first SSE event) | 4 | **92.0** | **69.6** | **198.6** | 30.3 | 198.6 |
| **TTFT** (time to first streamed text) | 4 | **1995.2** | **1378.1** | **5173.7** | 50.9 | 5173.7 |
| **E2E turn latency** | 4 | **2005.7** | **1388.6** | **5189.4** | 56.0 | 5189.4 |

- **Token consumption (`gpt-oss-20b`, 4 prompts):** `7,644` prompt + `1,349` completion tokens (`$0.000978` est.).
- **Note on deterministic fast-path:** Ambiguous empty-cart clarifications (*"Make it two"*) short-circuit deterministically in **`~15–80 ms`** with zero LLM token cost!

---

## 3. Official 40-Intent Token & Tool Summary (`groq / openai/gpt-oss-120b`)

Source: [`EVALUATION_RESULTS.json`](EVALUATION_RESULTS.json) (`22` completed intents, `18` quota-blocked; reconciled directly from PostgreSQL `tool_call_traces` & `agent_usage_records`):

- **Average tool calls per completed intent:** **`1.27`** (`28` MCP calls / `22` completed intents; 3 deterministic clarifications required `0` tools).
- **Total tokens consumed:** `102,248` prompt + `11,751` completion tokens.
- **Estimated cost (`$0.33 / $0.71` per 1M tokens):** **`$0.042085`** (~`$0.0019` per completed intent).
- **Latency breakdown insight:** Local MCP execution (`~58–172 ms` median) accounts for **< 5%** of total turn latency; **> 95%** of user-visible latency is upstream Groq inference and free-tier TPM pacing.
