import { backendFetchWithAuth, toNextJsonResponse } from "@/lib/server/bff";

export async function GET() {
  const result = await backendFetchWithAuth("/api/me/preferences/derived", { method: "GET" });
  return toNextJsonResponse(result);
}
