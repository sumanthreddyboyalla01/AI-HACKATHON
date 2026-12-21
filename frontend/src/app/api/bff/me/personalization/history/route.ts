import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function DELETE(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const result = await backendFetchWithAuth("/api/me/personalization/history", {
    method: "DELETE",
  });
  return toNextJsonResponse(result);
}
