import { backendFetchWithAuth, toNextJsonResponse } from "@/lib/server/bff";

export async function GET() {
  const result = await backendFetchWithAuth("/api/conversations", { method: "GET" });
  return toNextJsonResponse(result);
}
