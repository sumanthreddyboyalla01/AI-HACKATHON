import { NextRequest, NextResponse } from "next/server";

const PROTECTED_PREFIXES = [
  "/chat",
  "/browse",
  "/restaurants",
  "/groups",
  "/checkout",
  "/orders",
  "/profile",
];

export function middleware(req: NextRequest) {
  const { pathname, search } = req.nextUrl;
  const isProtected = PROTECTED_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
  if (!isProtected) return NextResponse.next();

  const hasAccess = Boolean(req.cookies.get("tg_access")?.value);
  const hasRefresh = Boolean(req.cookies.get("tg_refresh")?.value);
  if (!hasAccess && !hasRefresh) {
    const loginUrl = new URL("/login", req.url);
    loginUrl.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(loginUrl);
  }
  return NextResponse.next();
}

export const config = {
  matcher: [
    "/chat/:path*",
    "/browse/:path*",
    "/restaurants/:path*",
    "/groups/:path*",
    "/checkout/:path*",
    "/orders/:path*",
    "/profile/:path*",
  ],
};
