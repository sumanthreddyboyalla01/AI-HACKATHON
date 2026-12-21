import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import {
  COOKIE_CONF,
  COOKIE_HVA,
  NO_STORE_HEADERS,
  backendFetchWithAuth,
  clearCheckoutCookies,
  toNextJsonResponse,
  verifyCsrf,
} from "@/lib/server/bff";

export async function GET(req: NextRequest) {
  const qs = req.nextUrl.searchParams.toString();
  const result = await backendFetchWithAuth(`/api/orders${qs ? `?${qs}` : ""}`, { method: "GET" });
  return toNextJsonResponse(result);
}

/**
 * Place order strictly using server-held HttpOnly confirmation_id and optional big_order_ack_token.
 * Browser dev-tools cannot spoof prices, bypass approvals, or reuse a consumed token.
 */
export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;

  const store = await cookies();
  const confId = store.get(COOKIE_CONF)?.value;
  const hvaToken = store.get(COOKIE_HVA)?.value;

  if (!confId) {
    return NextResponse.json(
      {
        error: {
          code: "CONFIRMATION_REQUIRED",
          message: "Please preview your order and confirm it explicitly before placing.",
        },
      },
      { status: 409, headers: NO_STORE_HEADERS },
    );
  }

  const body: Record<string, unknown> = { confirmation_id: confId };
  if (hvaToken) body.big_order_ack_token = hvaToken;

  const result = await backendFetchWithAuth("/api/orders", {
    method: "POST",
    body: JSON.stringify(body),
  });

  const res = await toNextJsonResponse(result, {
    clearCheckoutOnOk: true,
  });
  if (!result.response.ok && [404, 409, 410].includes(result.response.status)) {
    const codeText = await result.response.clone().text().catch(() => "");
    if (
      codeText.includes("CONFIRMATION_") ||
      codeText.includes("EXPIRED") ||
      codeText.includes("INVALIDATED") ||
      codeText.includes("ALREADY_USED")
    ) {
      clearCheckoutCookies(res);
    }
  }
  return res;
}
