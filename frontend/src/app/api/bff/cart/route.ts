import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function GET(req: NextRequest) {
  const qs = req.nextUrl.searchParams.toString();
  const result = await backendFetchWithAuth(`/api/cart${qs ? `?${qs}` : ""}`, { method: "GET" });
  return toNextJsonResponse(result);
}

export async function DELETE(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const result = await backendFetchWithAuth("/api/cart", { method: "DELETE" });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}
