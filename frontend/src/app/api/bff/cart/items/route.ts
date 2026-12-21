import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  // Never forward any client-supplied price fields — backend prices are authoritative.
  const body = JSON.stringify({
    dish_id: raw.dish_id,
    quantity: raw.quantity ?? 1,
    replace_cart: Boolean(raw.replace_cart),
  });
  const result = await backendFetchWithAuth("/api/cart/items", { method: "POST", body });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}
