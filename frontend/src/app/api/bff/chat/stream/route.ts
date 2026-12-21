import { NextRequest, NextResponse } from "next/server";
import {
  NO_STORE_HEADERS,
  backendFetchWithAuth,
  clearAuthCookies,
  setAuthCookies,
  verifyCsrf,
} from "@/lib/server/bff";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;

  const raw = (await req.json().catch(() => ({}))) as Record<string, unknown>;
  const payload: Record<string, unknown> = {
    message: typeof raw.message === "string" ? raw.message : "",
  };
  if (typeof raw.conversation_id === "string" && raw.conversation_id) {
    payload.conversation_id = raw.conversation_id;
  }
  if (typeof raw.client_message_id === "string" && raw.client_message_id) {
    payload.client_message_id = raw.client_message_id;
  }

  const result = await backendFetchWithAuth("/api/chat/stream", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: req.signal,
  });

  if (!result.response.ok || !result.response.body) {
    const rawText = await result.response.text().catch(() => "");
    const res = new NextResponse(rawText || JSON.stringify({ detail: "Stream failed." }), {
      status: result.response.status,
      headers: { "Content-Type": "application/json", ...NO_STORE_HEADERS },
    });
    if (result.authCleared) clearAuthCookies(res);
    return res;
  }

  const res = new NextResponse(result.response.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-store, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
  if (result.refreshedTokens) setAuthCookies(res, result.refreshedTokens);
  return res;
}
