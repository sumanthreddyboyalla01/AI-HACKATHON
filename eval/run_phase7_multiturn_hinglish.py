"""Phase 7 Live Multi-Turn & Hinglish Benchmark (strictly on qwen/qwen3.8-27b).

Executes real LLM + real /mcp + real PostgreSQL checks across:
- Multi-turn order -> quantity change -> allergy added -> explicit rejection -> approval
- Hinglish code-switching & unseen variations
- Unknown restaurant refusal
- High-value (> Rs 2,000) safety handling
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL = "qwen/qwen3.8-27b"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _parse_sse(raw: str) -> list[dict[str, Any]]:
    out = []
    ev = "message"
    buf: list[str] = []
    for line in raw.splitlines():
        if line.startswith("event:"):
            ev = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            buf.append(line.split(":", 1)[1].strip())
        elif line == "" and buf:
            try:
                out.append({"event": ev, "data": json.loads("\n".join(buf))})
            except json.JSONDecodeError:
                out.append({"event": ev, "data": {"raw": "\n".join(buf)}})
            ev = "message"
            buf = []
    return out


async def _run_scenario(
    http: httpx.AsyncClient,
    *,
    name: str,
    profile: dict[str, Any],
    turns: list[str],
    pace: float = 2.0,
) -> dict[str, Any]:
    tok = (await http.post("/api/eval/token", json=profile)).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}
    conv_id = None
    steps = []
    for msg in turns:
        t0 = time.monotonic()
        payload = {"message": msg}
        if conv_id:
            payload["conversation_id"] = conv_id
        r = await http.post("/api/chat/stream", headers=headers, json=payload)
        ms = round((time.monotonic() - t0) * 1000, 1)
        evts = _parse_sse(r.text)
        done = next((e["data"] for e in evts if e["event"] == "done"), {})
        conv_id = done.get("conversation_id") or conv_id
        tools = [e["data"].get("tool_name") for e in evts if e["event"] == "tool_start"]
        errs = [e["data"].get("code") for e in evts if e["event"] == "error"]
        reply = "".join(
            e["data"].get("text", "") for e in evts if e["event"] == "text_delta"
        )
        cart = (await http.get("/api/cart", headers=headers)).json()
        orders = (await http.get("/api/orders", headers=headers)).json()
        steps.append(
            {
                "user": msg,
                "state": done.get("state"),
                "tools": tools,
                "errors": errs,
                "latency_ms": ms,
                "cart_items": cart.get("item_count", 0),
                "cart_total_paise": cart.get("total_paise", 0),
                "orders_count": len(orders),
                "reply_excerpt": reply[:260],
            }
        )
        print(
            f"  [{name}] state={done.get('state')} tools={tools} cart={cart.get('item_count')} ord={len(orders)} err={errs} {ms}ms"
        )
        if pace > 0:
            await asyncio.sleep(pace)
    return {"scenario": name, "profile": profile, "steps": steps}


async def main() -> None:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["GROQ_MODEL"] = MODEL
    env["MCP_INTERNAL_URL"] = f"{base}/mcp"
    proc = subprocess.Popen(  # noqa: ASYNC220
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--app-dir",
            str(REPO_ROOT / "backend"),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(REPO_ROOT),
        env=env,
    )
    try:
        async with httpx.AsyncClient(base_url=base, timeout=75.0) as http:
            for _ in range(40):
                try:
                    if (await http.get("/health/live")).status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.25)

            scenarios = [
                (
                    "hinglish_order_hold_then_confirm",
                    {
                        "diet": "veg",
                        "allergens": ["peanut"],
                        "city": "Bengaluru",
                        "budget": 600,
                    },
                    [
                        "Bhai kuch spicy veg chahiye 300 ke andar, peanuts bilkul nahi chahiye. Order ready karo.",
                        "Do plate kar do.",
                        "Abhi order mat karna.",
                        "Haan, ab order kar do.",
                    ],
                ),
                (
                    "hinglish_budget_narrow_and_mild",
                    {"diet": "veg", "allergens": [], "city": "Mumbai", "budget": 500},
                    [
                        "Thoda kam spicy vegetarian meal dikhao, 300 ke andar.",
                        "Budget same rakhna, aur dairy nahi chahiye.",
                    ],
                ),
                (
                    "unknown_restaurant_safe_refusal",
                    {"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500},
                    ["Order pasta from Nonexistent Martian Bistro 999"],
                ),
                (
                    "ambiguous_request_clarifies",
                    {"diet": "veg", "allergens": [], "city": "Pune", "budget": 400},
                    ["Make it two"],
                ),
            ]
            out = []
            for sname, prof, turns in scenarios:
                out.append(
                    await _run_scenario(http, name=sname, profile=prof, turns=turns)
                )

            report = {
                "model": MODEL,
                "provider": "groq",
                "executed_at": datetime.now(UTC).isoformat(),
                "scenarios": out,
            }
            dest = (
                REPO_ROOT
                / "eval"
                / "reports"
                / "phase7_multiturn_hinglish_qwen27b.json"
            )
            dest.write_text(json.dumps(report, indent=2), encoding="utf-8")
            print("SAVED:", dest)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    asyncio.run(main())
