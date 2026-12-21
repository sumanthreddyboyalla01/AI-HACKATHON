import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse } from "@/lib/server/bff";

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  const qs = req.nextUrl.searchParams.toString();
  const result = await backendFetchWithAuth(
    `/api/restaurants/${encodeURIComponent(id)}/menu${qs ? `?${qs}` : ""}`,
    { method: "GET" },
  );
  return toNextJsonResponse(result);
}
