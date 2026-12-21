import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const body = await req.text();
  const result = await backendFetchWithAuth("/api/groups/join", {
    method: "POST",
    body: body || "{}",
  });
  return toNextJsonResponse(result);
}
