import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function PUT(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const body = await req.text();
  const result = await backendFetchWithAuth("/api/me/personalization", {
    method: "PUT",
    body: body || "{}",
  });
  return toNextJsonResponse(result);
}
