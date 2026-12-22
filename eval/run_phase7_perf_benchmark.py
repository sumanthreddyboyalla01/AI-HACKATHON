"""Phase 7 Performance Benchmark (strictly separates MCP vs LLM vs SSE streaming latency).

Uses:
- Official MCP SDK client for pure MCP init + per-tool latencies (zero LLM cost).
- `openai/gpt-oss-20b` for live streaming agent TTFE / TTFT / E2E latency (separate budget).
- Concurrent MCP requests across independent users to validate multi-user behavior.
"""

import asyncio
import json
import os
import socket
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

REPO_ROOT = Path(__file__).resolve().parents[1]
LLM_MODEL = "openai/gpt-oss-20b"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _stats(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0, "mean_ms": None, "median_ms": None, "p95_ms": None}
    s = sorted(vals)
    p95_idx = min(len(s) - 1, round(0.95 * (len(s) - 1)))
    return {
        "n": len(s),
        "mean_ms": round(statistics.mean(s), 1),
        "median_ms": round(statistics.median(s), 1),
        "p95_ms": round(s[p95_idx], 1),
        "min_ms": round(s[0], 1),
        "max_ms": round(s[-1], 1),
    }


async def main() -> None:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    mcp_url = f"{base}/mcp"
    env = dict(os.environ)
    env["GROQ_MODEL"] = LLM_MODEL
    env["MCP_INTERNAL_URL"] = mcp_url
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
        async with httpx.AsyncClient(base_url=base, timeout=60.0) as http:
            for _ in range(40):
                try:
                    if (await http.get("/health/live")).status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.25)

            tok = (
                await http.post(
                    "/api/eval/token",
                    json={
                        "diet": "veg",
                        "allergens": ["peanut"],
                        "city": "Bengaluru",
                        "budget": 500,
                    },
                )
            ).json()["token"]

            init_ms: list[float] = []
            tool_ms: dict[str, list[float]] = {
                "search_restaurants": [],
                "view_cart": [],
                "get_menu": [],
            }
            for _ in range(5):
                t0 = time.monotonic()
                async with (
                    streamablehttp_client(
                        mcp_url, headers={"Authorization": f"Bearer {tok}"}
                    ) as (read, write, _),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    init_ms.append((time.monotonic() - t0) * 1000)

                    ts = time.monotonic()
                    res_s = await session.call_tool(
                        "search_restaurants",
                        {"city": "Bengaluru", "open_only": True, "limit": 5},
                    )
                    tool_ms["search_restaurants"].append((time.monotonic() - ts) * 1000)

                    tv = time.monotonic()
                    await session.call_tool("view_cart", {})
                    tool_ms["view_cart"].append((time.monotonic() - tv) * 1000)

                    sc = getattr(res_s, "structuredContent", None) or {}
                    rests = sc.get("restaurants") or []
                    if rests:
                        tm = time.monotonic()
                        await session.call_tool(
                            "get_menu", {"restaurant_id": rests[0]["id"]}
                        )
                        tool_ms["get_menu"].append((time.monotonic() - tm) * 1000)

            # 5-way concurrent independent MCP searches
            tokens5 = [
                (
                    await http.post(
                        "/api/eval/token",
                        json={
                            "diet": "veg",
                            "allergens": [],
                            "city": "Bengaluru",
                            "budget": 500,
                        },
                    )
                ).json()["token"]
                for _ in range(5)
            ]

            async def one_conc(t: str) -> float:
                tc = time.monotonic()
                async with (
                    streamablehttp_client(
                        mcp_url, headers={"Authorization": f"Bearer {t}"}
                    ) as (read, write, _),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    await session.call_tool(
                        "search_restaurants", {"city": "Bengaluru", "limit": 3}
                    )
                return (time.monotonic() - tc) * 1000

            conc_ms = await asyncio.gather(*(one_conc(t) for t in tokens5))

            # Live streaming agent TTFE / TTFT / E2E on 4 real prompts (gpt-oss-20b)
            prompts = [
                "Show me spicy veg options under 300 in Bengaluru",
                "Something nice",
                "Show me Jain dinner options",
                "Make it two",
            ]
            ttfe_list: list[float] = []
            ttft_list: list[float] = []
            e2e_list: list[float] = []
            errors_list: list[str] = []
            tok_prompt = 0
            tok_comp = 0
            for p_text in prompts:
                ptok = (
                    await http.post(
                        "/api/eval/token",
                        json={
                            "diet": "veg",
                            "allergens": [],
                            "city": "Bengaluru",
                            "budget": 500,
                        },
                    )
                ).json()["token"]
                t0 = time.monotonic()
                ttfe = None
                ttft = None
                async with http.stream(
                    "POST",
                    "/api/chat/stream",
                    headers={"Authorization": f"Bearer {ptok}"},
                    json={"message": p_text},
                ) as resp:
                    cur_ev = "message"
                    async for line in resp.aiter_lines():
                        if line.startswith("event:"):
                            cur_ev = line.split(":", 1)[1].strip()
                            if ttfe is None:
                                ttfe = (time.monotonic() - t0) * 1000
                        elif line.startswith("data:"):
                            raw_d = line.split(":", 1)[1].strip()
                            try:
                                d = json.loads(raw_d)
                            except json.JSONDecodeError:
                                d = {}
                            if (
                                cur_ev == "text_delta"
                                and d.get("text")
                                and ttft is None
                            ):
                                ttft = (time.monotonic() - t0) * 1000
                            elif cur_ev == "usage":
                                tok_prompt += int(d.get("prompt_tokens") or 0)
                                tok_comp += int(d.get("completion_tokens") or 0)
                            elif cur_ev == "error":
                                errors_list.append(str(d.get("code") or d))
                e2e_list.append((time.monotonic() - t0) * 1000)
                if ttfe is not None:
                    ttfe_list.append(ttfe)
                if ttft is not None:
                    ttft_list.append(ttft)
                await asyncio.sleep(1.5)

            est_cost = round((tok_prompt * 0.075 + tok_comp * 0.30) / 1_000_000, 6)
            report = {
                "executed_at": datetime.now(UTC).isoformat(),
                "environment": {
                    "python": sys.version.split()[0],
                    "db": "PostgreSQL 18.6 (local)",
                },
                "mcp_initialize": _stats(init_ms),
                "mcp_tools": {k: _stats(v) for k, v in tool_ms.items()},
                "mcp_5way_concurrent_init_plus_search": _stats(list(conc_ms)),
                "live_agent_streaming": {
                    "model": LLM_MODEL,
                    "sample_prompts": len(prompts),
                    "errors": errors_list,
                    "ttfe_ms": _stats(ttfe_list),
                    "ttft_ms": _stats(ttft_list),
                    "e2e_ms": _stats(e2e_list),
                    "prompt_tokens": tok_prompt,
                    "completion_tokens": tok_comp,
                    "estimated_cost_usd": est_cost,
                },
            }
            dest = REPO_ROOT / "eval" / "reports" / "phase7_perf_benchmark.json"
            dest.write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(json.dumps(report, indent=2))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    asyncio.run(main())
