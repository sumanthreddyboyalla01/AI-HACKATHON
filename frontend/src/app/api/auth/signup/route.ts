import { NextRequest, NextResponse } from "next/server";
import {
  NO_STORE_HEADERS,
  getBackendBaseUrl,
  setAuthCookies,
} from "@/lib/server/bff";

export async function POST(req: NextRequest) {
  let body: string;
  try {
    body = JSON.stringify(await req.json());
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON payload." },
      { status: 400, headers: NO_STORE_HEADERS },
    );
  }

  const upstream = await fetch(`${getBackendBaseUrl()}/api/auth/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    cache: "no-store",
  });
  const data = (await upstream.json().catch(() => ({}))) as Record<string, unknown>;
  if (!upstream.ok) {
    return NextResponse.json(data, { status: upstream.status, headers: NO_STORE_HEADERS });
  }

  const res = NextResponse.json({ authenticated: true }, { status: 201, headers: NO_STORE_HEADERS });
  setAuthCookies(res, {
    access_token: String(data.access_token),
    refresh_token: String(data.refresh_token),
    expires_in: typeof data.expires_in === "number" ? data.expires_in : undefined,
  });
  return res;
}
