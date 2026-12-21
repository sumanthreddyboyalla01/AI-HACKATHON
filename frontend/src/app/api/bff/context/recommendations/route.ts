import { backendFetchWithAuth, toNextJsonResponse } from "@/lib/server/bff";

export const dynamic = "force-dynamic";

export async function GET() {
  const result = await backendFetchWithAuth("/api/context/recommendations", { method: "GET" });
  return toNextJsonResponse(result);
}
