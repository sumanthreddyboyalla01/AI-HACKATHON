import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import {
  NO_STORE_HEADERS,
  backendFetchWithAuth,
  clearGroupCheckoutCookies,
  groupConfCookieName,
  groupHvaCookieName,
  toNextJsonResponse,
  verifyCsrf,
} from "@/lib/server/bff";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id } = await context.params;

  const store = await cookies();
  const confirmationId = store.get(groupConfCookieName(id))?.value;
  if (!confirmationId) {
    return NextResponse.json(
      {
        error: {
          code: "CONFIRMATION_REQUIRED",
          message: "Generate a fresh group preview before placing the order.",
        },
      },
      { status: 400, headers: NO_STORE_HEADERS },
    );
  }
  const hvaToken = store.get(groupHvaCookieName(id))?.value;

  const payload: Record<string, unknown> = { confirmation_id: confirmationId };
  if (hvaToken) payload.big_order_ack_token = hvaToken;

  const result = await backendFetchWithAuth(
    `/api/groups/${encodeURIComponent(id)}/place-order`,
    { method: "POST", body: JSON.stringify(payload) },
  );
  return toNextJsonResponse(result, {
    afterOk: (res) => clearGroupCheckoutCookies(res, id),
  });
}
