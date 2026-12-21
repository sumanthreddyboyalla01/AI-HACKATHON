import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ id: string; itemId: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id, itemId } = await context.params;
  const result = await backendFetchWithAuth(
    `/api/groups/${encodeURIComponent(id)}/items/${encodeURIComponent(itemId)}`,
    { method: "DELETE" },
  );
  return toNextJsonResponse(result);
}
