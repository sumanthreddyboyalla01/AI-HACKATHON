import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse } from "@/lib/server/bff";

export async function GET(
  _req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  const result = await backendFetchWithAuth(`/api/conversations/${encodeURIComponent(id)}`, {
    method: "GET",
  });
  return toNextJsonResponse(result);
}
