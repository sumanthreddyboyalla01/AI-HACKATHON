#!/usr/bin/env python3
"""Zero-secret deployment verification script for Twiggy Genie.

Verifies the mandatory competition evaluator contract against any running
local, staging, or production base URL:
  1. GET /health/ready -> 200
  2. POST /mcp without Bearer token -> 401
  3. POST /api/eval/token -> 200 returning bearer token
  4. Authenticated /mcp tools/list -> all 8 mandatory tools + outputSchema
  5. Forged Origin header on /mcp -> 403
  6. place_order with invalid confirmation_id -> isError=True (never places order)
"""

import argparse
import json
import sys
import urllib.error
import urllib.request

MANDATORY_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _req(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    timeout: float = 15.0,
) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    hdrs = dict(headers or {})
    if payload is not None:
        hdrs.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


def verify(base_url: str) -> None:
    base = base_url.rstrip("/")

    st, body = _req(f"{base}/health/ready")
    assert st == 200, f"/health/ready returned {st}: {body[:200]}"
    print("OK 1/6 GET /health/ready -> 200")

    st, _ = _req(
        f"{base}/mcp",
        method="POST",
        payload={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert st == 401, f"Unauthenticated /mcp expected 401, got {st}"
    print("OK 2/6 Unauthenticated POST /mcp -> 401")

    st, body = _req(
        f"{base}/api/eval/token",
        method="POST",
        payload={
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert st == 200, f"POST /api/eval/token returned {st}: {body[:200]}"
    token = json.loads(body).get("token", "")
    assert isinstance(token, str) and len(token) > 20, "Missing/short eval token"
    print("OK 3/6 POST /api/eval/token -> 200 (isolated bearer token minted)")

    mcp_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
    }
    st, body = _req(
        f"{base}/mcp",
        method="POST",
        headers=mcp_headers,
        payload={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert st == 200, f"Authenticated /mcp tools/list returned {st}: {body[:200]}"
    parsed = json.loads(body)
    tools = (parsed.get("result") or {}).get("tools") or []
    names = {t.get("name") for t in tools}
    missing = MANDATORY_TOOLS - names
    assert not missing, f"Missing mandatory MCP tools: {sorted(missing)}"
    no_schema = [
        t.get("name") for t in tools if not isinstance(t.get("outputSchema"), dict)
    ]
    assert not no_schema, f"Tools missing outputSchema: {no_schema}"
    print(
        f"OK 4/6 Authenticated /mcp tools/list -> {len(tools)} tools, all 8 mandatory + outputSchema"
    )

    st, _ = _req(
        f"{base}/mcp",
        method="POST",
        headers={**mcp_headers, "Origin": "https://evil.example"},
        payload={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
    )
    assert st == 403, f"Forged Origin expected 403 on /mcp, got {st}"
    print("OK 5/6 Forged Origin on /mcp -> 403")

    st, body = _req(
        f"{base}/mcp",
        method="POST",
        headers=mcp_headers,
        payload={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {"confirmation_id": "invalid_smoke_token_0000"},
            },
        },
    )
    assert st == 200, f"place_order call failed transport: {st}"
    res = json.loads(body).get("result") or {}
    assert res.get("isError") is True, (
        f"place_order MUST reject invalid confirmation: {res}"
    )
    print("OK 6/6 place_order with invalid confirmation -> isError=True")
    print("DEPLOYMENT_VERIFICATION_PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--base-url", required=True, help="e.g. https://api.example.com"
    )
    args = parser.parse_args()
    try:
        verify(args.base_url)
    except AssertionError as exc:
        print(f"DEPLOYMENT_VERIFICATION_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
