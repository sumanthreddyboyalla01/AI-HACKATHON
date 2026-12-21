"use client";

import React, { useEffect, useRef, useState } from "react";
import { Loader2, Mic, Pause, Play, Square, Volume2 } from "lucide-react";
import { getCsrfCookie } from "@/lib/client-api";

interface VoiceRecordButtonProps {
  disabled?: boolean;
  onTranscript: (text: string, notice?: string) => void;
  onError: (msg: string) => void;
}

const MAX_RECORD_SECONDS = 60;

export function VoiceRecordButton({ disabled, onTranscript, onError }: VoiceRecordButtonProps) {
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const startedAtRef = useRef<number>(0);

  const cleanup = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    recorderRef.current = null;
    setRecording(false);
    setElapsed(0);
  };

  useEffect(() => cleanup, []);

  const startRecording = async () => {
    if (typeof window === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      onError("Microphone recording is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      cancelledRef.current = false;

      const mimeType = MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : MediaRecorder.isTypeSupported("audio/ogg")
          ? "audio/ogg"
          : "";
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
      recorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      recorder.onstop = async () => {
        const durSec = Math.max(0.5, (Date.now() - startedAtRef.current) / 1000);
        const wasCancelled = cancelledRef.current;
        const blobType = recorder.mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type: blobType });
        cleanup();
        if (wasCancelled || blob.size === 0) return;

        setTranscribing(true);
        try {
          const ext = blobType.includes("ogg") ? "ogg" : "webm";
          const fd = new FormData();
          fd.append("file", blob, `voice-note.${ext}`);
          fd.append("duration_seconds", String(Math.min(MAX_RECORD_SECONDS, durSec)));
          const csrf = getCsrfCookie();
          const res = await fetch("/api/bff/voice/transcribe", {
            method: "POST",
            headers: csrf ? { "X-CSRF-Token": csrf } : {},
            body: fd,
          });
          const data = (await res.json().catch(() => ({}))) as {
            text?: string;
            notice?: string;
            detail?: string;
            error?: { message?: string };
          };
          if (!res.ok) {
            onError(
              data.error?.message ||
                data.detail ||
                "Could not transcribe audio. Try typing your message.",
            );
            return;
          }
          if (!data.text?.trim()) {
            onError("No speech detected in that recording. Please try again.");
            return;
          }
          onTranscript(data.text.trim(), data.notice);
        } catch {
          onError("Voice transcription failed due to a network error.");
        } finally {
          setTranscribing(false);
        }
      };

      startedAtRef.current = Date.now();
      recorder.start();
      setRecording(true);
      setElapsed(0);
      timerRef.current = setInterval(() => {
        const sec = Math.floor((Date.now() - startedAtRef.current) / 1000);
        setElapsed(sec);
        if (sec >= MAX_RECORD_SECONDS && recorderRef.current?.state === "recording") {
          recorderRef.current.stop();
        }
      }, 250);
    } catch (err) {
      cleanup();
      const name = err instanceof Error ? err.name : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        onError("Microphone access was denied. Enable it in browser settings to use voice input.");
      } else {
        onError("Could not start microphone recording on this device.");
      }
    }
  };

  const stopAndTranscribe = () => {
    cancelledRef.current = false;
    if (recorderRef.current?.state === "recording") {
      recorderRef.current.stop();
    }
  };

  const cancelRecording = () => {
    cancelledRef.current = true;
    if (recorderRef.current?.state === "recording") {
      recorderRef.current.stop();
    } else {
      cleanup();
    }
  };

  if (transcribing) {
    return (
      <span
        role="status"
        className="inline-flex h-10 items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-2.5 text-xs text-[var(--ink-secondary)]"
      >
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
        Transcribing...
      </span>
    );
  }

  if (recording) {
    return (
      <div className="inline-flex items-center gap-1.5" role="status" aria-live="polite">
        <button
          type="button"
          onClick={stopAndTranscribe}
          aria-label="Stop recording and transcribe"
          className="inline-flex h-10 items-center gap-1.5 rounded-md bg-[var(--accent)] px-3 text-xs font-medium text-white hover:opacity-90"
        >
          <Square className="h-3 w-3 fill-current" aria-hidden="true" />
          <span>{elapsed}s · Stop</span>
        </button>
        <button
          type="button"
          onClick={cancelRecording}
          className="inline-flex h-10 items-center rounded-md border border-[var(--border)] px-2.5 text-xs text-[var(--ink-secondary)] hover:text-[var(--ink)]"
        >
          Cancel
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => void startRecording()}
      aria-label="Record voice message"
      title="Record English or Hinglish speech (editable before sending; never auto-places orders)"
      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-[var(--border-strong)] bg-[var(--bg)] text-[var(--ink-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)] disabled:opacity-40"
    >
      <Mic className="h-4 w-4" aria-hidden="true" />
    </button>
  );
}

export function SpeechOutputButton({ text, autoPlay = false }: { text: string; autoPlay?: boolean }) {
  const [status, setStatus] = useState<"idle" | "playing" | "paused">("idle");
  const [supported, setSupported] = useState(false);
  const autoPlayedRef = useRef(false);

  useEffect(() => {
    const ok = typeof window !== "undefined" && "speechSynthesis" in window;
    setSupported(ok);
    if (ok && autoPlay && !autoPlayedRef.current && text.trim()) {
      autoPlayedRef.current = true;
      const synth = window.speechSynthesis;
      synth.cancel();
      const utter = new SpeechSynthesisUtterance(text.replace(/[*_`#]/g, ""));
      utter.lang = "en-IN";
      utter.rate = 1.0;
      utter.onend = () => setStatus("idle");
      utter.onerror = () => setStatus("idle");
      setStatus("playing");
      synth.speak(utter);
    }
    return () => {
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, [autoPlay, text]);

  if (!supported || !text.trim()) return null;

  const play = () => {
    const synth = window.speechSynthesis;
    if (status === "paused") {
      synth.resume();
      setStatus("playing");
      return;
    }
    synth.cancel();
    const utter = new SpeechSynthesisUtterance(text.replace(/[*_`#]/g, ""));
    utter.lang = "en-IN";
    utter.rate = 1.0;
    utter.onend = () => setStatus("idle");
    utter.onerror = () => setStatus("idle");
    setStatus("playing");
    synth.speak(utter);
  };

  const pause = () => {
    window.speechSynthesis.pause();
    setStatus("paused");
  };

  const stop = () => {
    window.speechSynthesis.cancel();
    setStatus("idle");
  };

  return (
    <div className="mt-1.5 inline-flex items-center gap-1.5 text-[11px] text-[var(--ink-muted)]">
      {status === "playing" ? (
        <button
          type="button"
          onClick={pause}
          aria-label="Pause spoken reply"
          className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-1.5 py-0.5 hover:text-[var(--ink)]"
        >
          <Pause className="h-3 w-3" aria-hidden="true" />
          Pause
        </button>
      ) : (
        <button
          type="button"
          onClick={play}
          aria-label={status === "paused" ? "Resume spoken reply" : "Read reply aloud"}
          className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-1.5 py-0.5 hover:text-[var(--ink)]"
        >
          {status === "paused" ? (
            <Play className="h-3 w-3" aria-hidden="true" />
          ) : (
            <Volume2 className="h-3 w-3" aria-hidden="true" />
          )}
          {status === "paused" ? "Resume" : "Listen"}
        </button>
      )}
      {status !== "idle" && (
        <button
          type="button"
          onClick={stop}
          aria-label="Stop spoken reply"
          className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-1.5 py-0.5 hover:text-[var(--danger)]"
        >
          <Square className="h-2.5 w-2.5 fill-current" aria-hidden="true" />
          Stop
        </button>
      )}
    </div>
  );
}
