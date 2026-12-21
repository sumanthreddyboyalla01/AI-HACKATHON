import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function PATCH(
  req: NextRequest,
  context: { params: Promise<{ dishId: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { dishId } = await context.params;
  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const body = JSON.stringify({ quantity: raw.quantity });
  const result = await backendFetchWithAuth(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "PATCH",
    body,
  });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ dishId: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { dishId } = await context.params;
  const result = await backendFetchWithAuth(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "DELETE",
  });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}
