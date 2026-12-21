import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function GET() {
  const result = await backendFetchWithAuth("/api/me/profile", { method: "GET" });
  return toNextJsonResponse(result);
}

export async function PUT(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const body = await req.text();
  const result = await backendFetchWithAuth("/api/me/profile", {
    method: "PUT",
    body,
  });
  return toNextJsonResponse(result, { clearCheckoutOnOk: true });
}
