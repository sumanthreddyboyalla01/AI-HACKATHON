import { NextRequest } from "next/server";
import {
  backendFetchWithAuth,
  setConfirmationCookie,
  toNextJsonResponse,
  verifyCsrf,
} from "@/lib/server/bff";

/**
 * Generates an authoritative server preview and stores confirmation_id ONLY in an HttpOnly cookie.
 * The browser never sees raw confirmation_id or hash internals.
 */
export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;

  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const payload: Record<string, unknown> = {};
  if (typeof raw.address_id === "string" && raw.address_id.trim()) {
    payload.address_id = raw.address_id.trim();
  }
  if (typeof raw.per_order_budget_inr === "number" && raw.per_order_budget_inr > 0) {
    payload.per_order_budget_inr = Math.floor(raw.per_order_budget_inr);
  }

  const result = await backendFetchWithAuth("/api/orders/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });

  return toNextJsonResponse(result, {
    transform: (json) => {
      if (!json || typeof json !== "object") return json;
      const obj = json as Record<string, unknown>;
      // Strip raw confirmation_id and internal hashes before returning to browser JS
      const safe = { ...obj };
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
          setConfirmationCookie(res, obj.confirmation_id, ttl);
        }
      }
    },
  });
}
