import { NextRequest, NextResponse } from "next/server";
import {
  NO_STORE_HEADERS,
  backendFetchWithAuth,
  setAuthCookies,
} from "@/lib/server/bff";

export const dynamic = "force-dynamic";

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  const lastEventId =
    req.headers.get("last-event-id") ?? req.nextUrl.searchParams.get("last_event_id");
  const qs = new URLSearchParams();
  if (lastEventId) qs.set("last_event_id", lastEventId);
  if (req.nextUrl.searchParams.get("once") === "true") qs.set("once", "true");

  const headers = new Headers();
  if (lastEventId) headers.set("Last-Event-ID", lastEventId);

  const result = await backendFetchWithAuth(
    `/api/orders/${encodeURIComponent(id)}/events${qs.toString() ? `?${qs.toString()}` : ""}`,
    {
      method: "GET",
      headers,
      signal: req.signal,
    },
  );

  if (!result.response.ok || !result.response.body) {
    const errText = await result.response.text().catch(() => "");
    return new NextResponse(errText || "Unable to stream order events.", {
      status: result.response.status,
      headers: NO_STORE_HEADERS,
    });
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
