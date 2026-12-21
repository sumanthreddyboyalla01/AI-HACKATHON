"""Real Groq Whisper (`whisper-large-v3-turbo`) audio transcription API (Stage B).

Security rules:
- Authenticated only; rate-limited.
- Strict MIME/extension allowlist, 5 MB max size, bounded duration hint (<= 60s).
- Streams bytes directly from memory to Groq Whisper — NEVER persists raw audio to disk.
- Marks output `untrusted_transcript: true`; UI displays editable transcript before sending.
- Transcripts never directly execute checkout or bypass confirmation gates.
"""

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.api.deps import AuthContext, enforce_rate_limit, get_current_auth
from app.core.config import Settings, get_settings

router = APIRouter(prefix="/api/voice", tags=["voice"])

ALLOWED_AUDIO_TYPES = {
    "audio/webm",
    "audio/ogg",
    "audio/wav",
    "audio/x-wav",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/m4a",
    "audio/flac",
}
ALLOWED_EXTENSIONS = (".webm", ".ogg", ".wav", ".mp3", ".mpeg", ".mp4", ".m4a", ".flac")
MAX_AUDIO_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_DURATION_SECONDS = 60.0
WHISPER_MODEL = "whisper-large-v3-turbo"


@router.post("/transcribe")
async def transcribe_audio(
    request: Request,
    file: UploadFile = File(...),
    language: str | None = Form(default=None),
    duration_seconds: float | None = Form(default=None),
    auth: AuthContext = Depends(get_current_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Transcribe English/Hinglish speech using real Groq Whisper without storing raw audio."""
    enforce_rate_limit(
        request,
        bucket=f"voice:{auth.user_id}",
        limit=20,
        settings=settings,
    )

    if duration_seconds is not None and (
        duration_seconds <= 0 or duration_seconds > MAX_DURATION_SECONDS
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Audio duration must be between 1 and {int(MAX_DURATION_SECONDS)} seconds.",
        )

    filename = (file.filename or "recording.webm").lower()
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if content_type not in ALLOWED_AUDIO_TYPES and not filename.endswith(ALLOWED_EXTENSIONS):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported audio format. Use webm, wav, ogg, mp3, m4a, mp4, or flac.",
        )

    raw_bytes = await file.read(MAX_AUDIO_BYTES + 1)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio recording is empty.",
        )
    if len(raw_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Audio file exceeds the 5 MB limit.",
        )

    if not settings.groq_api_key or len(settings.groq_api_key.strip()) < 10:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Speech transcription service is not configured on this server.",
        )

    url = f"{settings.groq_base_url.rstrip('/')}/audio/transcriptions"
    form_data: dict[str, str] = {
        "model": WHISPER_MODEL,
        "response_format": "json",
    }
    if language in ("en", "hi"):
        form_data["language"] = language

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                data=form_data,
                files={
                    "file": (
                        filename,
                        raw_bytes,
                        content_type or "audio/webm",
                    )
                },
            )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Transcription provider unreachable ({type(exc).__name__}).",
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Transcription provider returned HTTP {resp.status_code}.",
        )

    data = resp.json()
    transcript = str(data.get("text") or "").strip()
    return {
        "text": transcript,
        "provider": "groq",
        "model": WHISPER_MODEL,
        "untrusted_transcript": True,
        "stored": False,
        "notice": (
            "Review and edit transcript before sending. Voice transcripts never auto-place orders."
        ),
    }
