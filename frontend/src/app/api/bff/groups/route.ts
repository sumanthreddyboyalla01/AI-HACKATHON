import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export const dynamic = "force-dynamic";

export async function GET() {
  const result = await backendFetchWithAuth("/api/groups", { method: "GET" });
  return toNextJsonResponse(result);
}

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const body = await req.text();
  const result = await backendFetchWithAuth("/api/groups", {
    method: "POST",
    body: body || "{}",
  });
  return toNextJsonResponse(result);
}
