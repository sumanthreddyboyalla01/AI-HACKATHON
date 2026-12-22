"""Real Groq Whisper (`whisper-large-v3-turbo`) audio transcription API (Stage B).

Security rules:
- Authenticated only; rate-limited.
- Strict MIME/extension allowlist, 5 MB max size, bounded duration hint (<= 60s).
- Streams bytes directly from memory to Groq Whisper — NEVER persists raw audio to disk.
- Marks output `untrusted_transcript: true`; UI displays editable transcript before sending.
- Transcripts never directly execute checkout or bypass confirmation gates.
"""

import io
import wave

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


def _validate_audio_magic_bytes(raw: bytes, filename: str, content_type: str) -> bool:
    """Verify actual container magic bytes so spoofed text files with .wav/.mp3 fail (TG-14)."""
    if len(raw) < 12:
        return False
    # WAV: RIFF....WAVE
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return True
    # WebM / MKV (EBML)
    if raw[:4] == b"\x1a\x45\xdf\xa3":
        return True
    # OGG
    if raw[:4] == b"OggS":
        return True
    # FLAC
    if raw[:4] == b"fLaC":
        return True
    # MP3 (ID3 tag or MPEG sync frame)
    if raw[:3] == b"ID3" or (raw[0] == 0xFF and (raw[1] & 0xE0) == 0xE0):
        return True
    # MP4 / M4A (ftyp box at offset 4)
    if raw[4:8] == b"ftyp":
        return True
    _ = (filename, content_type)
    return False


def _extract_wav_duration_seconds(raw: bytes) -> float | None:
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(raw), "rb") as wf:
                rate = wf.getframerate()
                frames = wf.getnframes()
                if rate <= 0:
                    return -1.0
                return frames / float(rate)
        except Exception:  # noqa: BLE001
            return -1.0
    return None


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

    cl_hdr = request.headers.get("content-length")
    if cl_hdr:
        try:
            if int(cl_hdr) > MAX_AUDIO_BYTES + 256 * 1024:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Audio file exceeds the 5 MB limit.",
                )
        except ValueError:
            pass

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
    if not _validate_audio_magic_bytes(raw_bytes, filename, content_type):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Invalid audio file contents (magic bytes did not match supported formats).",
        )
    wav_dur = _extract_wav_duration_seconds(raw_bytes)
    if wav_dur is not None and (wav_dur <= 0 or wav_dur > MAX_DURATION_SECONDS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Audio duration must be between 1 and {int(MAX_DURATION_SECONDS)} seconds.",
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
