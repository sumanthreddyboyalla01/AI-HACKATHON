import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const body = JSON.stringify({
    old_dish_id: raw.old_dish_id,
    new_dish_id: raw.new_dish_id,
    ...(raw.quantity !== undefined ? { quantity: raw.quantity } : {}),
  });
  const result = await backendFetchWithAuth("/api/cart/substitute", { method: "POST", body });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}
