import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ id: string; pid: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id, pid } = await context.params;
  const result = await backendFetchWithAuth(
    `/api/groups/${encodeURIComponent(id)}/participants/${encodeURIComponent(pid)}`,
    { method: "DELETE" },
  );
  return toNextJsonResponse(result);
}
