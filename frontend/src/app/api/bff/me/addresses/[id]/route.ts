import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function PUT(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id } = await context.params;
  const body = await req.text();
  const result = await backendFetchWithAuth(`/api/me/addresses/${encodeURIComponent(id)}`, {
    method: "PUT",
    body,
  });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id } = await context.params;
  const result = await backendFetchWithAuth(`/api/me/addresses/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}
