import type { ApiErrorPayload } from "./types";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code?: string;
  public readonly policyRule?: string | null;
  public readonly suggestedAction?: string | null;

  constructor(payload: ApiErrorPayload) {
    super(payload.message);
    this.name = "ApiClientError";
    this.status = payload.status;
    this.code = payload.code;
    this.policyRule = payload.policy_rule;
    this.suggestedAction = payload.suggested_action;
  }
}

export function getCsrfCookie(): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(/(?:^|;\s*)tg_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

export function buildJsonHeaders(extra?: HeadersInit): Headers {
  const h = new Headers(extra);
  if (!h.has("Content-Type")) h.set("Content-Type", "application/json");
  const csrf = getCsrfCookie();
  if (csrf) h.set("X-CSRF-Token", csrf);
  return h;
}

export async function parseErrorResponse(res: Response): Promise<ApiClientError> {
  let code: string | undefined;
  let message = `Request failed (${res.status}).`;
  let policyRule: string | null = null;
  let suggestedAction: string | null = null;

  try {
    const data = (await res.json()) as Record<string, unknown>;
    if (typeof data.error === "object" && data.error !== null) {
      const err = data.error as Record<string, unknown>;
      code = typeof err.code === "string" ? err.code : undefined;
      message = typeof err.message === "string" ? err.message : message;
      policyRule = typeof err.policy_rule === "string" ? err.policy_rule : null;
      suggestedAction = typeof err.suggested_action === "string" ? err.suggested_action : null;
    } else if (typeof data.detail === "string") {
      message = data.detail;
    } else if (Array.isArray(data.detail) && data.detail.length > 0) {
      const first = data.detail[0] as Record<string, unknown>;
      message = typeof first.msg === "string" ? first.msg : "Please check your inputs.";
    }
  } catch {
    // Keep fallback status message
  }

  return new ApiClientError({
    status: res.status,
    code,
    message,
    policy_rule: policyRule,
    suggested_action: suggestedAction,
  });
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers =
    method === "GET" || method === "HEAD"
      ? new Headers(init.headers)
      : buildJsonHeaders(init.headers);

  const res = await fetch(path, {
    ...init,
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}
