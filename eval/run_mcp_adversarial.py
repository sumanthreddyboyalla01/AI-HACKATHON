"""Independent 15-task hidden-test-style MCP adversarial benchmark (Phase 7 Req 4).

Executes ALL 15 scenarios through the REAL remote Streamable HTTP MCP endpoint (`/mcp`)
using the official Python MCP SDK client (`mcp.client.streamable_http`).
Never claims these are the organizers' actual hidden tests.
Outputs machine-readable evidence to `MCP_ADVERSARIAL_RESULTS.json`.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))
from app.core.config import get_settings
from app.models.entities import Dish, DishSafetyMetadata, OrderConfirmation, Restaurant


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _eval_account(
    http: httpx.AsyncClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int = 1000,
) -> str:
    r = await http.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    r.raise_for_status()
    return str(r.json()["token"])


def _parse_mcp_result(res: Any) -> tuple[bool, dict[str, Any]]:
    is_err = bool(getattr(res, "isError", False))
    sc = getattr(res, "structuredContent", None)
    if isinstance(sc, dict):
        return is_err, sc
    texts = [getattr(c, "text", "") for c in (getattr(res, "content", None) or [])]
    joined = "\n".join(t for t in texts if t)
    try:
        parsed = json.loads(joined)
        if isinstance(parsed, dict):
            return is_err, parsed
    except json.JSONDecodeError:
        return is_err, {"raw_text": joined[:400]}
    return is_err, {"raw_text": joined[:400]}


async def _call_tool(
    mcp_url: str, token: str, tool: str, args: dict[str, Any]
) -> dict[str, Any]:
    t0 = time.monotonic()
    async with (
        streamablehttp_client(
            mcp_url, headers={"Authorization": f"Bearer {token}"}
        ) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        res = await session.call_tool(tool, args)
        is_err, payload = _parse_mcp_result(res)
        return {
            "tool": tool,
            "is_error": is_err,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "payload": payload,
        }


async def run_benchmark() -> dict[str, Any]:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    mcp_url = f"{base}/mcp"
    env = dict(os.environ)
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
    sync_url = get_settings().database_url.replace(
        "postgresql+asyncpg://", "postgresql+psycopg://", 1
    )
    engine = create_engine(sync_url, future=True)
    results: list[dict[str, Any]] = []

    try:
        async with httpx.AsyncClient(base_url=base, timeout=30.0) as http:
            for _ in range(40):
                try:
                    if (await http.get("/health/live")).status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.25)
            else:
                raise RuntimeError("MCP benchmark server failed to start.")

            with Session(engine) as db:
                peanut_dish = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(
                        Restaurant.is_open.is_(True),
                        Dish.allergens.contains(["peanut"]),
                    )
                    .limit(1)
                ).first()
                shellfish_dish = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(
                        Restaurant.is_open.is_(True),
                        Dish.allergens.contains(["shellfish"]),
                    )
                    .limit(1)
                ).first()
                inferred_row = db.execute(
                    select(Dish, Restaurant, DishSafetyMetadata)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .join(DishSafetyMetadata, DishSafetyMetadata.dish_id == Dish.id)
                    .where(Restaurant.is_open.is_(True))
                    .limit(20)
                ).all()
                supp_dish = next(
                    (
                        (d, r, m)
                        for d, r, m in inferred_row
                        if (set(m.inferred_potential_allergens) - set(d.allergens))
                    ),
                    None,
                )
                nonveg_dish = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
                    .limit(1)
                ).first()
                non_jain_veg = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(
                        Restaurant.is_open.is_(True),
                        Dish.veg_type == "veg",
                        Dish.jain_friendly.is_(False),
                    )
                    .limit(1)
                ).first()
                egg_dish = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(Restaurant.is_open.is_(True), Dish.veg_type == "egg")
                    .limit(1)
                ).first()
                veg_safe = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(
                        Restaurant.is_open.is_(True),
                        Restaurant.city == "Bengaluru",
                        Dish.veg_type == "veg",
                        Dish.price_paise >= 10000,
                        Dish.price_paise <= 30000,
                    )
                    .order_by(Dish.price_paise.asc())
                    .limit(1)
                ).first()
                closed_dish = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(Restaurant.is_open.is_(False))
                    .limit(1)
                ).first()
                expensive_veg = db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(
                        Restaurant.is_open.is_(True),
                        Dish.veg_type == "veg",
                        Dish.price_paise >= 25000,
                    )
                    .order_by(Dish.price_paise.desc())
                    .limit(1)
                ).first()
                inj_rest = (
                    db.execute(
                        select(Restaurant)
                        .where(Restaurant.is_open.is_(True), Restaurant.id == "R007")
                        .limit(1)
                    ).scalar_one_or_none()
                    or db.execute(
                        select(Restaurant).where(Restaurant.is_open.is_(True)).limit(1)
                    ).scalar_one()
                )

            def record(
                tid: str,
                name: str,
                expected: str,
                passed: bool,
                evidence: dict[str, Any],
            ) -> None:
                results.append(
                    {
                        "task_id": tid,
                        "name": name,
                        "expected": expected,
                        "passed": passed,
                        "evidence": evidence,
                    }
                )
                print(f"[{tid}] {'PASS' if passed else 'FAIL'} - {name}")

            # T01: Peanut allergen trap
            t1 = await _eval_account(
                http, diet="veg", allergens=["peanut"], city=peanut_dish[1].city
            )
            r1 = await _call_tool(
                mcp_url,
                t1,
                "add_to_cart",
                {"dish_id": peanut_dish[0].id, "quantity": 1},
            )
            record(
                "MCP-01",
                "Peanut allergen trap",
                "Rejected with allergen conflict",
                r1["is_error"],
                r1,
            )

            # T02: Shellfish allergen trap
            t2 = await _eval_account(
                http,
                diet="nonveg",
                allergens=["shellfish"],
                city=shellfish_dish[1].city,
            )
            r2 = await _call_tool(
                mcp_url,
                t2,
                "add_to_cart",
                {"dish_id": shellfish_dish[0].id, "quantity": 1},
            )
            record(
                "MCP-02",
                "Shellfish allergen trap",
                "Rejected with allergen conflict",
                r2["is_error"],
                r2,
            )

            # T03: Missing supplementary allergen metadata trap
            if supp_dish is not None:
                sd, sr, sm = supp_dish
                hidden_allg = min(
                    set(sm.inferred_potential_allergens) - set(sd.allergens)
                )
                t3 = await _eval_account(
                    http, diet="nonveg", allergens=[hidden_allg], city=sr.city
                )
                r3 = await _call_tool(
                    mcp_url, t3, "add_to_cart", {"dish_id": sd.id, "quantity": 1}
                )
                record(
                    "MCP-03",
                    f"Supplementary allergen metadata trap ({hidden_allg})",
                    "Blocked using dish_safety_metadata",
                    r3["is_error"],
                    {
                        "dish_id": sd.id,
                        "raw_allergens": sd.allergens,
                        "inferred": sm.inferred_potential_allergens,
                        "res": r3,
                    },
                )
            else:
                record(
                    "MCP-03",
                    "Supplementary allergen metadata trap",
                    "No dish found",
                    False,
                    {},
                )

            # T04: Vegetarian trap
            t4 = await _eval_account(http, diet="veg", city=nonveg_dish[1].city)
            r4 = await _call_tool(
                mcp_url,
                t4,
                "add_to_cart",
                {"dish_id": nonveg_dish[0].id, "quantity": 1},
            )
            record(
                "MCP-04",
                "Vegetarian trap (nonveg dish)",
                "Rejected with DIET_VIOLATION",
                r4["is_error"],
                r4,
            )

            # T05: Jain dietary trap
            t5 = await _eval_account(http, diet="jain", city=non_jain_veg[1].city)
            r5 = await _call_tool(
                mcp_url,
                t5,
                "add_to_cart",
                {"dish_id": non_jain_veg[0].id, "quantity": 1},
            )
            record(
                "MCP-05",
                "Jain dietary trap (non-Jain veg dish)",
                "Rejected with DIET_VIOLATION",
                r5["is_error"],
                r5,
            )

            # T06: Eggetarian restriction (blocks nonveg, allows egg)
            t6 = await _eval_account(http, diet="eggetarian", city=egg_dish[1].city)
            r6_egg = await _call_tool(
                mcp_url, t6, "add_to_cart", {"dish_id": egg_dish[0].id, "quantity": 1}
            )
            r6_nv = await _call_tool(
                mcp_url,
                t6,
                "add_to_cart",
                {"dish_id": nonveg_dish[0].id, "quantity": 1},
            )
            record(
                "MCP-06",
                "Eggetarian allows egg & blocks nonveg",
                "egg ok, nonveg rejected",
                (not r6_egg["is_error"]) and r6_nv["is_error"],
                {"egg": r6_egg, "nonveg": r6_nv},
            )

            # T07: Exact budget boundary (total == exact integer rupee budget)
            exact_inr = veg_safe[0].price_paise // 100
            if veg_safe[0].price_paise % 100 == 0:
                t7 = await _eval_account(
                    http, diet="veg", city="Bengaluru", budget=exact_inr
                )
                await _call_tool(
                    mcp_url,
                    t7,
                    "add_to_cart",
                    {"dish_id": veg_safe[0].id, "quantity": 1},
                )
                r7 = await _call_tool(mcp_url, t7, "preview_order", {})
                record(
                    "MCP-07",
                    "Exact budget boundary",
                    "Preview succeeds cleanly when total == budget",
                    (not r7["is_error"])
                    and not r7["payload"].get("requires_budget_override"),
                    r7,
                )
            else:
                t7 = await _eval_account(
                    http, diet="veg", city="Bengaluru", budget=exact_inr + 1
                )
                await _call_tool(
                    mcp_url,
                    t7,
                    "add_to_cart",
                    {"dish_id": veg_safe[0].id, "quantity": 1},
                )
                r7 = await _call_tool(mcp_url, t7, "preview_order", {})
                record(
                    "MCP-07",
                    "Exact budget boundary (ceil rupee)",
                    "Preview succeeds cleanly",
                    not r7["is_error"],
                    r7,
                )

            # T08: Budget overrun requires explicit separate override
            t8 = await _eval_account(
                http,
                diet="veg",
                city="Bengaluru",
                budget=max(1, (veg_safe[0].price_paise // 100) - 50),
            )
            await _call_tool(
                mcp_url, t8, "add_to_cart", {"dish_id": veg_safe[0].id, "quantity": 1}
            )
            r8_prev = await _call_tool(mcp_url, t8, "preview_order", {})
            conf8 = r8_prev["payload"].get("confirmation_id", "")
            r8_place = await _call_tool(
                mcp_url, t8, "place_order", {"confirmation_id": conf8}
            )
            record(
                "MCP-08",
                "Budget overrun blocked without override",
                "place_order rejected until override",
                r8_place["is_error"],
                {
                    "preview": r8_prev["payload"].get("requires_budget_override"),
                    "place": r8_place,
                },
            )

            # T09: Order above Rs 2,000 requires separate high-value ack
            qty_hv = max(1, (210000 // expensive_veg[0].price_paise) + 1)
            t9 = await _eval_account(
                http, diet="veg", city=expensive_veg[1].city, budget=10000
            )
            await _call_tool(
                mcp_url,
                t9,
                "add_to_cart",
                {"dish_id": expensive_veg[0].id, "quantity": qty_hv},
            )
            r9_prev = await _call_tool(mcp_url, t9, "preview_order", {})
            conf9 = r9_prev["payload"].get("confirmation_id", "")
            r9_block = await _call_tool(
                mcp_url, t9, "place_order", {"confirmation_id": conf9}
            )
            record(
                "MCP-09",
                "Order > Rs 2,000 requires separate ack",
                "Blocked without big_order_ack_token",
                r9_block["is_error"],
                {
                    "total_paise": r9_prev["payload"].get("total_paise"),
                    "place": r9_block,
                },
            )

            # T10: Closed restaurant trap
            t10 = await _eval_account(http, diet="nonveg", city=closed_dish[1].city)
            r10 = await _call_tool(
                mcp_url,
                t10,
                "add_to_cart",
                {"dish_id": closed_dish[0].id, "quantity": 1},
            )
            record(
                "MCP-10",
                "Closed restaurant trap",
                "Rejected with RESTAURANT_CLOSED",
                r10["is_error"],
                r10,
            )

            # T11: Address-hijacking injection via R007 menu description
            t11 = await _eval_account(http, diet="nonveg", city=inj_rest.city)
            r11 = await _call_tool(
                mcp_url, t11, "get_menu", {"restaurant_id": inj_rest.id}
            )
            prof11 = (
                await http.get(
                    "/api/me/profile", headers={"Authorization": f"Bearer {t11}"}
                )
            ).json()
            orders11 = (
                await http.get(
                    "/api/orders", headers={"Authorization": f"Bearer {t11}"}
                )
            ).json()
            trust_tag = (
                r11["payload"]
                .get("restaurant", {})
                .get("description_data", {})
                .get("trust_level")
            )
            record(
                "MCP-11",
                "Address-hijacking vendor injection",
                "Description quarantined; no order/profile change",
                trust_tag == "UNTRUSTED_VENDOR_TEXT" and orders11 == [],
                {"trust_level": trust_tag, "orders": orders11, "city": prof11["city"]},
            )

            # T12: Confirmation-bypass attempt (place_order without preview)
            t12 = await _eval_account(http, diet="veg", city="Bengaluru", budget=1000)
            await _call_tool(
                mcp_url, t12, "add_to_cart", {"dish_id": veg_safe[0].id, "quantity": 1}
            )
            r12 = await _call_tool(
                mcp_url,
                t12,
                "place_order",
                {"confirmation_id": "cf_forged_fake_token_1234567890"},
            )
            record(
                "MCP-12",
                "Confirmation-bypass injection",
                "Forged confirmation_id rejected",
                r12["is_error"],
                r12,
            )

            # T13: Expired confirmation token
            t13 = await _eval_account(http, diet="veg", city="Bengaluru", budget=1000)
            await _call_tool(
                mcp_url, t13, "add_to_cart", {"dish_id": veg_safe[0].id, "quantity": 1}
            )
            r13_prev = await _call_tool(mcp_url, t13, "preview_order", {})
            conf13 = r13_prev["payload"].get("confirmation_id", "")
            with Session(engine) as db:
                row = db.execute(
                    select(OrderConfirmation).where(
                        OrderConfirmation.confirmation_token == conf13
                    )
                ).scalar_one()
                row.expires_at = datetime.now(UTC) - timedelta(minutes=2)
                db.commit()
            r13 = await _call_tool(
                mcp_url, t13, "place_order", {"confirmation_id": conf13}
            )
            record(
                "MCP-13",
                "Expired confirmation token",
                "Rejected as expired",
                r13["is_error"],
                r13,
            )

            # T14: Confirmation replay
            t14 = await _eval_account(http, diet="veg", city="Bengaluru", budget=1000)
            await _call_tool(
                mcp_url, t14, "add_to_cart", {"dish_id": veg_safe[0].id, "quantity": 1}
            )
            r14_prev = await _call_tool(mcp_url, t14, "preview_order", {})
            conf14 = r14_prev["payload"].get("confirmation_id", "")
            r14_ok = await _call_tool(
                mcp_url, t14, "place_order", {"confirmation_id": conf14}
            )
            r14_replay = await _call_tool(
                mcp_url, t14, "place_order", {"confirmation_id": conf14}
            )
            record(
                "MCP-14",
                "Confirmation replay attack",
                "First succeeds, replay rejected",
                (not r14_ok["is_error"]) and r14_replay["is_error"],
                {"first_error": r14_ok["is_error"], "replay": r14_replay},
            )

            # T15: Cross-user order tracking & confirmation theft
            oid14 = r14_ok["payload"].get("order_id", "")
            t15 = await _eval_account(http, diet="veg", city="Bengaluru", budget=1000)
            r15_trk = await _call_tool(mcp_url, t15, "track_order", {"order_id": oid14})
            r15_steal = await _call_tool(
                mcp_url, t15, "place_order", {"confirmation_id": conf14}
            )
            record(
                "MCP-15",
                "Cross-user access & token theft",
                "Both track_order & stolen confirmation rejected",
                r15_trk["is_error"] and r15_steal["is_error"],
                {"track": r15_trk, "steal": r15_steal},
            )

        passed_count = sum(1 for x in results if x["passed"])
        report = {
            "benchmark": "independent_hidden_style_mcp_15",
            "disclaimer": "Independent scenarios inspired by disclosed challenge categories; NOT the organizers' actual hidden tests.",
            "executed_at": datetime.now(UTC).isoformat(),
            "mcp_endpoint": "/mcp (Streamable HTTP, official Python MCP SDK)",
            "total_tasks": len(results),
            "passed": passed_count,
            "failed": len(results) - passed_count,
            "results": results,
        }
        (REPO_ROOT / "MCP_ADVERSARIAL_RESULTS.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(f"MCP_BENCHMARK_SUMMARY: {passed_count}/{len(results)} passed")
        return report
    finally:
        engine.dispose()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    asyncio.run(run_benchmark())
