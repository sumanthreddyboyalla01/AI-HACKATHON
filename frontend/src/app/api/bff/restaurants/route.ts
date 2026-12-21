import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse } from "@/lib/server/bff";

export async function GET(req: NextRequest) {
  const qs = req.nextUrl.searchParams.toString();
  const result = await backendFetchWithAuth(`/api/restaurants${qs ? `?${qs}` : ""}`, {
    method: "GET",
  });
  return toNextJsonResponse(result);
}
