import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";
import {
  COOKIE_ACCESS,
  COOKIE_REFRESH,
  NO_STORE_HEADERS,
  clearAuthCookies,
  getBackendBaseUrl,
  verifyCsrf,
} from "@/lib/server/bff";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;

  const store = await cookies();
  const accessToken = store.get(COOKIE_ACCESS)?.value;
  const refreshToken = store.get(COOKIE_REFRESH)?.value;

  if (accessToken) {
    await fetch(`${getBackendBaseUrl()}/api/auth/logout`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(refreshToken ? { refresh_token: refreshToken } : {}),
      cache: "no-store",
    }).catch(() => undefined);
  }

  const res = NextResponse.json({ message: "Signed out." }, { headers: NO_STORE_HEADERS });
  clearAuthCookies(res);
  return res;
}
