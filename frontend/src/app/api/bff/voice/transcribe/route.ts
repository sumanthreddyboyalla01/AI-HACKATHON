import { NextRequest } from "next/server";
import { backendFetchWithAuth, toNextJsonResponse, verifyCsrf } from "@/lib/server/bff";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const csrfErr = verifyCsrf(req);
  if (csrfErr) return csrfErr;

  const formData = await req.formData();
  const file = formData.get("file");
  if (!file || !(file instanceof Blob)) {
    return Response.json(
      { error: { code: "AUDIO_REQUIRED", message: "No audio recording received." } },
      { status: 400 },
    );
  }

  const outbound = new FormData();
  outbound.append("file", file, file instanceof File && file.name ? file.name : "recording.webm");
  const language = formData.get("language");
  if (typeof language === "string" && (language === "en" || language === "hi")) {
    outbound.append("language", language);
  }
  const dur = formData.get("duration_seconds");
  if (typeof dur === "string" && dur.trim()) {
    outbound.append("duration_seconds", dur.trim());
  }

  const result = await backendFetchWithAuth("/api/voice/transcribe", {
    method: "POST",
    body: outbound,
  });
  return toNextJsonResponse(result);
}
