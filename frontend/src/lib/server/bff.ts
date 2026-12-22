import crypto from "crypto";
import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

export const COOKIE_ACCESS = "tg_access";
export const COOKIE_REFRESH = "tg_refresh";
export const COOKIE_CSRF = "tg_csrf";
export const COOKIE_CONF = "tg_conf";
export const COOKIE_HVA = "tg_hva";

export function groupConfCookieName(groupId: string): string {
  const safe = groupId.replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 48);
  return `tg_grp_conf_${safe}`;
}

export function groupHvaCookieName(groupId: string): string {
  const safe = groupId.replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 48);
  return `tg_grp_hva_${safe}`;
}

export function getBackendBaseUrl(): string {
  return (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
}

function isSecureCookie(): boolean {
  if (process.env.COOKIE_SECURE === "true") return true;
  if (process.env.COOKIE_SECURE === "false") return false;
  return process.env.NODE_ENV === "production" && process.env.ALLOW_HTTP_COOKIES !== "true";
}

export function generateCsrfToken(): string {
  return crypto.randomBytes(24).toString("base64url");
}

function timingSafeEqualStr(a: string, b: string): boolean {
  const ab = Buffer.from(a);
  const bb = Buffer.from(b);
  if (ab.length !== bb.length) return false;
  return crypto.timingSafeEqual(ab, bb);
}

/** Validate double-submit CSRF token and same-origin Origin header on state-changing routes. */
export function verifyCsrf(req: NextRequest): NextResponse | null {
  const method = req.method.toUpperCase();
  if (method === "GET" || method === "HEAD" || method === "OPTIONS") {
    return null;
  }

  const origin = req.headers.get("origin");
  if (origin) {
    try {
      const originHost = new URL(origin).host;
      const reqHost = req.headers.get("host");
      if (reqHost && originHost !== reqHost) {
        return NextResponse.json(
          { error: { code: "CSRF_ORIGIN_MISMATCH", message: "Cross-origin request blocked." } },
          { status: 403, headers: NO_STORE_HEADERS },
        );
      }
    } catch {
      return NextResponse.json(
        { error: { code: "CSRF_INVALID_ORIGIN", message: "Invalid Origin header." } },
        { status: 403, headers: NO_STORE_HEADERS },
      );
    }
  }

  const cookieCsrf = req.cookies.get(COOKIE_CSRF)?.value ?? "";
  const headerCsrf = req.headers.get("x-csrf-token") ?? "";
  if (!cookieCsrf || !headerCsrf || !timingSafeEqualStr(cookieCsrf, headerCsrf)) {
    return NextResponse.json(
      { error: { code: "CSRF_INVALID", message: "Missing or invalid CSRF token." } },
      { status: 403, headers: NO_STORE_HEADERS },
    );
  }
  return null;
}

export const NO_STORE_HEADERS = {
  "Cache-Control": "no-store, no-cache, must-revalidate, private",
  Pragma: "no-cache",
};

export function setAuthCookies(
  res: NextResponse,
  tokens: { access_token: string; refresh_token: string; expires_in?: number },
  csrfToken?: string,
): void {
  const secure = isSecureCookie();
  const accessMaxAge = Math.max(60, Math.min(tokens.expires_in ?? 1800, 14400));
  res.cookies.set(COOKIE_ACCESS, tokens.access_token, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure,
    maxAge: accessMaxAge,
  });
  res.cookies.set(COOKIE_REFRESH, tokens.refresh_token, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure,
    maxAge: 60 * 60 * 24 * 7,
  });
  const csrf = csrfToken ?? generateCsrfToken();
  res.cookies.set(COOKIE_CSRF, csrf, {
    httpOnly: false, // readable by JS strictly for double-submit X-CSRF-Token header
    sameSite: "lax",
    path: "/",
    secure,
    maxAge: 60 * 60 * 24 * 7,
  });
}

export function clearAuthCookies(res: NextResponse): void {
  for (const name of [COOKIE_ACCESS, COOKIE_REFRESH, COOKIE_CSRF, COOKIE_CONF, COOKIE_HVA]) {
    res.cookies.set(name, "", { path: "/", maxAge: 0 });
  }
}

export function clearCheckoutCookies(res: NextResponse): void {
  res.cookies.set(COOKIE_CONF, "", { httpOnly: true, path: "/", maxAge: 0 });
  res.cookies.set(COOKIE_HVA, "", { httpOnly: true, path: "/", maxAge: 0 });
}

export function setConfirmationCookie(res: NextResponse, confirmationId: string, ttlSeconds: number): void {
  res.cookies.set(COOKIE_CONF, confirmationId, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure: isSecureCookie(),
    maxAge: Math.max(10, Math.min(ttlSeconds, 1800)),
  });
  // Always clear stale high-value token when creating a fresh preview
  res.cookies.set(COOKIE_HVA, "", { httpOnly: true, path: "/", maxAge: 0 });
}

export function setHighValueCookie(res: NextResponse, ackToken: string): void {
  res.cookies.set(COOKIE_HVA, ackToken, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure: isSecureCookie(),
    maxAge: 600,
  });
}

export function setGroupConfirmationCookie(
  res: NextResponse,
  groupId: string,
  confirmationId: string,
  ttlSeconds: number,
): void {
  res.cookies.set(groupConfCookieName(groupId), confirmationId, {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    secure: isSecureCookie(),
    maxAge: Math.max(10, Math.min(ttlSeconds, 1800)),
  });
  res.cookies.set(groupHvaCookieName(groupId), "", { httpOnly: true, path: "/", maxAge: 0 });
}

export function clearGroupCheckoutCookies(res: NextResponse, groupId: string): void {
  res.cookies.set(groupConfCookieName(groupId), "", { httpOnly: true, path: "/", maxAge: 0 });
  res.cookies.set(groupHvaCookieName(groupId), "", { httpOnly: true, path: "/", maxAge: 0 });
}

export interface BackendFetchResult {
  response: Response;
  refreshedTokens?: { access_token: string; refresh_token: string; expires_in?: number };
  authCleared?: boolean;
}

/**
 * Forward an authenticated request to FastAPI using HttpOnly cookie JWTs.
 * Automatically rotates refresh tokens once on 401. Never logs or leaks tokens.
 */
export async function backendFetchWithAuth(
  path: string,
  init: RequestInit & { accessToken?: string; refreshToken?: string } = {},
): Promise<BackendFetchResult> {
  const store = await cookies();
  const accessToken = init.accessToken ?? store.get(COOKIE_ACCESS)?.value;
  const refreshToken = init.refreshToken ?? store.get(COOKIE_REFRESH)?.value;
  const baseUrl = getBackendBaseUrl();

  const buildHeaders = (token?: string): Headers => {
    const h = new Headers(init.headers);
    if (token) h.set("Authorization", `Bearer ${token}`);
    if (!h.has("Content-Type") && init.body && typeof init.body === "string") {
      h.set("Content-Type", "application/json");
    }
    return h;
  };

  if (!accessToken && !refreshToken) {
    return {
      response: new Response(
        JSON.stringify({ error: { code: "AUTH_REQUIRED", message: "Please sign in to continue." } }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      ),
    };
  }

  let refreshedTokens: BackendFetchResult["refreshedTokens"];
  let tokenToUse = accessToken;

  if (!tokenToUse && refreshToken) {
    const r = await fetch(`${baseUrl}/api/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
      cache: "no-store",
    });
    if (r.ok) {
      refreshedTokens = (await r.json()) as BackendFetchResult["refreshedTokens"];
      tokenToUse = refreshedTokens?.access_token;
    } else {
      return {
        response: new Response(
          JSON.stringify({ error: { code: "SESSION_EXPIRED", message: "Your session expired. Please sign in again." } }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        ),
        authCleared: true,
      };
    }
  }

  const firstRes = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers: buildHeaders(tokenToUse),
    cache: "no-store",
  });

  if (firstRes.status !== 401 || !refreshToken || refreshedTokens) {
    return { response: firstRes, refreshedTokens };
  }

  // Attempt single silent refresh rotation
  const refreshRes = await fetch(`${baseUrl}/api/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
    cache: "no-store",
  });
  if (!refreshRes.ok) {
    return { response: firstRes, authCleared: true };
  }

  const newPair = (await refreshRes.json()) as {
    access_token: string;
    refresh_token: string;
    expires_in?: number;
  };
  const retryRes = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers: buildHeaders(newPair.access_token),
    cache: "no-store",
  });
  return { response: retryRes, refreshedTokens: newPair };
}

export async function toNextJsonResponse(
  result: BackendFetchResult,
  options?: {
    transform?: (json: unknown) => unknown;
    afterOk?: (res: NextResponse, rawJson: unknown) => void;
    clearCheckoutOnOk?: boolean;
  },
): Promise<NextResponse> {
  const { response, refreshedTokens, authCleared } = result;
  if (response.status === 204) {
    const emptyRes = new NextResponse(null, { status: 204, headers: NO_STORE_HEADERS });
    if (refreshedTokens) setAuthCookies(emptyRes, refreshedTokens);
    if (authCleared) clearAuthCookies(emptyRes);
    if (options?.clearCheckoutOnOk) clearCheckoutCookies(emptyRes);
    return emptyRes;
  }

  const rawText = await response.text();
  let parsed: unknown = null;
  try {
    parsed = rawText ? JSON.parse(rawText) : null;
  } catch {
    parsed = { detail: rawText || "Unexpected server response." };
  }

  const body = options?.transform && response.ok ? options.transform(parsed) : parsed;
  const res = NextResponse.json(body, { status: response.status, headers: NO_STORE_HEADERS });
  if (refreshedTokens) setAuthCookies(res, refreshedTokens);
  if (authCleared) clearAuthCookies(res);
  if (response.ok && options?.clearCheckoutOnOk) clearCheckoutCookies(res);
  if (response.ok && options?.afterOk) options.afterOk(res, parsed);
  return res;
}
