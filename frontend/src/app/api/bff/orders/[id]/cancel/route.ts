import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id } = await context.params;
  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const body = JSON.stringify(
    typeof raw.reason === "string" && raw.reason.trim() ? { reason: raw.reason.trim() } : {},
  );
  const result = await backendFetchWithAuth(`/api/orders/${encodeURIComponent(id)}/cancel`, {
    method: "POST",
    body,
  });
  return toNextJsonResponse(result);
}
