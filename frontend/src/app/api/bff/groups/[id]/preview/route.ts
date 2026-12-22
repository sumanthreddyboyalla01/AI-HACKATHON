import { NextRequest } from "next/server";
import {
  backendFetchWithAuth,
  setGroupConfirmationCookie,
  toNextJsonResponse,
  verifyCsrf,
} from "@/lib/server/bff";

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;
  const { id } = await context.params;
  const body = await req.text();
  const result = await backendFetchWithAuth(
    `/api/groups/${encodeURIComponent(id)}/preview`,
    { method: "POST", body: body || "{}" },
  );
  return toNextJsonResponse(result, {
    transform: (json) => {
      if (!json || typeof json !== "object") return json;
      const safe = { ...(json as Record<string, unknown>) };
      delete safe.confirmation_id;
      delete safe.cart_hash;
      delete safe.policy_hash;
      return { ...safe, has_confirmation_cookie: true };
    },
    afterOk: (res, rawJson) => {
      if (rawJson && typeof rawJson === "object") {
        const obj = rawJson as Record<string, unknown>;
        if (typeof obj.confirmation_id === "string") {
          const ttl = typeof obj.ttl_seconds === "number" ? obj.ttl_seconds : 300;
          setGroupConfirmationCookie(res, id, obj.confirmation_id, ttl);
        }
      }
    },
  });
}
