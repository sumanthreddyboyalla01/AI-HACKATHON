# Known Limitations, Security Advisories & Deployment Blockers

This document lists every known limitation honestly as of Phase 7 (`base be80f16`).

---

## 1. Environment & Container Parity (Deployment Blocker)
- **Local runtime:** Python **`3.14.11`** + PostgreSQL **`18.6`** (`127.0.0.1:5433`).
- **Docker CLI:** `Docker version 29.10.1` is installed locally, **but the Docker Desktop Linux engine daemon is offline** (`open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`).
- **Target production stack (`Python 3.12` + `PostgreSQL 16` Compose):** Configured and ready in [`docker-compose.yml`](docker-compose.yml) and [`.github/workflows/ci.yml`](.github/workflows/ci.yml), **not yet executed end-to-end** in this local session. Must be run on a Docker-enabled host or GitHub Actions runner before cloud deployment.

## 2. Dependency Security — Next.js Nested `postcss@8.4.31` Advisory
- **Affected package:** `node_modules/next/node_modules/postcss@8.4.31` (bundled inside `next@15.5.31`). Direct `@tailwindcss/postcss@4.3.5` and `vite@7.3.8` already resolve to patched **`postcss@8.5.35`**.
- **Advisories (`npm audit --omit=dev`):**
  - `GHSA-qx2v-qp2m-jg93` (moderate, `<8.5.10`): XSS via unescaped `</style>` in CSS stringify output.
  - `GHSA-6g55-p6wh-862q` (high, `<=8.5.11`): `.map` file disclosure via attacker-controlled `sourceMappingURL`.
  - `GHSA-fxqj-rqcc-2cmp` (moderate, `<=8.5.22`): incomplete fix when `from` is unset.
  - `GHSA-r28c-9q8g-f849` (high, `<=8.5.17`): path traversal in previous source-map auto-loading.
- **Actual exposure:** **Build-time CSS compiler only.** Twiggy Genie never feeds untrusted user CSS or source maps into Next.js's internal PostCSS pipeline at runtime.
- **Remediation options & decision:** npm's only non-override fix is a SemVer-major jump to **`next@16.5.3`**. Accepted as residual build-time risk for Phase 7 rather than destabilizing the app without a dedicated Next.js 16 migration branch. No advisories were suppressed.

## 3. Upstream LLM Free-Tier Rate Limits
- Groq free-tier enforces **`100` requests/day** and **`8,000` tokens/minute** per model:
  - Official 40-intent eval (`openai/gpt-oss-120b`): completed `22/40`; remaining `18` (`ID 23–40`) were **`provider_quota_blocked` (`HTTP 429`)**.
  - Live multi-turn/Hinglish run (`qwen/qwen3.8-27b`): consecutive turns triggered TPM `429` retry delays hitting the `45s` timeout.
- **Mitigation:** Upgrade Groq tier or configure `GEMINI_API_KEY` fallback in `.env` for production/live judging.

## 4. Dataset Limitations & Safety Disclaimers
- **12 verified dish-level dataset-limited intents:** `{5, 6, 10, 15, 17, 20, 24, 29, 31, 34, 38, 40}` (e.g., zero paneer biryani in open Pune restaurants, zero soy-free Chinese dishes, zero tree-nut-free desserts `≤ ₹150` in open Mumbai/Hyderabad venues, `Spice House 7` closed/missing in Bengaluru).
- **Allergen metadata:** Supplementary ingredient-based metadata (`dish_safety_metadata`, 157 rows) strengthens enforcement, **but cannot guarantee medical allergen safety or prevent kitchen cross-contamination**.
- **Simulated delivery & zero extra fees:** Order lifecycle progression (`PLACED → ... → DELIVERED`) is simulated server-side; checkout totals equal the sum of authoritative dish prices (zero invented delivery fees/GST per challenge rules).

## 5. Browser Voice Capture
- Server-side Groq Whisper (`whisper-large-v3-turbo`) is live-verified on generated English speech WAV (`HTTP 200`, exact transcript).
- Physical microphone capture (`MediaRecorder` / `getUserMedia`) and OS TTS voices (`window.speechSynthesis`) depend on browser permissions and device audio hardware; automated headless Chromium validates UI rendering, toggles, and security boundaries only.

## 6. Minor Non-Blocking Test Deprecation Warnings
- `pytest` emitted `60` upstream deprecation warnings (`asyncio_default_fixture_loop_scope`, `alembic` `path_separator`, `streamable_http_client` alias, SQLAlchemy `ARRAY.any()`). Zero test failures.
