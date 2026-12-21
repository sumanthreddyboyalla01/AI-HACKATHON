import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import {
  COOKIE_ACCESS,
  COOKIE_CSRF,
  COOKIE_REFRESH,
  NO_STORE_HEADERS,
  backendFetchWithAuth,
  clearAuthCookies,
  generateCsrfToken,
  setAuthCookies,
} from "@/lib/server/bff";

export async function GET() {
  const store = await cookies();
  const hasAny = Boolean(store.get(COOKIE_ACCESS)?.value || store.get(COOKIE_REFRESH)?.value);
  if (!hasAny) {
    return NextResponse.json(
      { authenticated: false, profile: null },
      { status: 200, headers: NO_STORE_HEADERS },
    );
  }

  const result = await backendFetchWithAuth("/api/me/profile", { method: "GET" });
  if (!result.response.ok) {
    const res = NextResponse.json(
      { authenticated: false, profile: null },
      { status: 200, headers: NO_STORE_HEADERS },
    );
    if (result.authCleared || result.response.status === 401) clearAuthCookies(res);
    return res;
  }

  const profile = await result.response.json();
  const res = NextResponse.json(
    { authenticated: true, profile },
    { status: 200, headers: NO_STORE_HEADERS },
  );
  if (result.refreshedTokens) {
    setAuthCookies(res, result.refreshedTokens);
  } else if (!store.get(COOKIE_CSRF)?.value) {
    res.cookies.set(COOKIE_CSRF, generateCsrfToken(), {
      httpOnly: false,
      sameSite: "lax",
      path: "/",
      secure: process.env.NODE_ENV === "production" && process.env.ALLOW_HTTP_COOKIES !== "true",
      maxAge: 60 * 60 * 24 * 7,
    });
  }
  return res;
}
