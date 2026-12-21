import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id } = await context.params;
  const body = await req.text();
  const result = await backendFetchWithAuth(
    `/api/groups/${encodeURIComponent(id)}/items`,
    { method: "POST", body: body || "{}" },
  );
  return toNextJsonResponse(result);
}
