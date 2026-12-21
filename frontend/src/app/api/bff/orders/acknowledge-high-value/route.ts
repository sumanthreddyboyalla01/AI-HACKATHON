import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import {
  COOKIE_CONF,
  NO_STORE_HEADERS,
  backendFetchWithAuth,
  clearCheckoutCookies,
  setHighValueCookie,
  toNextJsonResponse,
  verifyCsrf,
} from "@/lib/server/bff";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;

  const store = await cookies();
  const confId = store.get(COOKIE_CONF)?.value;
  if (!confId) {
    return NextResponse.json(
      {
        error: {
          code: "CONFIRMATION_REQUIRED",
          message: "No active preview found. Please generate a fresh order preview first.",
        },
      },
      { status: 409, headers: NO_STORE_HEADERS },
    );
  }

  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  if (raw.explicit_acknowledgement !== true) {
    return NextResponse.json(
      {
        error: {
          code: "HIGH_VALUE_ACK_REQUIRED",
          message: "Explicit >₹2,000 acknowledgement is required.",
        },
      },
      { status: 400, headers: NO_STORE_HEADERS },
    );
  }

  const result = await backendFetchWithAuth("/api/orders/acknowledge-high-value", {
    method: "POST",
    body: JSON.stringify({
      confirmation_id: confId,
      explicit_acknowledgement: true,
    }),
  });

  if (!result.response.ok && [404, 409, 410].includes(result.response.status)) {
    const res = await toNextJsonResponse(result);
    clearCheckoutCookies(res);
    return res;
  }

  return toNextJsonResponse(result, {
    transform: (json) => {
      if (!json || typeof json !== "object") return json;
      const safe = { ...(json as Record<string, unknown>) };
      delete safe.confirmation_id;
      delete safe.big_order_ack_token;
      return { ...safe, big_order_acked: true };
    },
    afterOk: (res, rawJson) => {
      if (rawJson && typeof rawJson === "object") {
        const obj = rawJson as Record<string, unknown>;
        if (typeof obj.big_order_ack_token === "string") {
          setHighValueCookie(res, obj.big_order_ack_token);
        }
      }
    },
  });
}
