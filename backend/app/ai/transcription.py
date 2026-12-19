"""Speech-to-text. faster-whisper (local, open source) when installed with cached weights; otherwise
reports `transcription_unavailable` honestly — it never fabricates a transcript."""
from __future__ import annotations

import logging
import time
from functools import lru_cache

from app.config import get_settings
from app.observability.telemetry import record_event

log = logging.getLogger("m2e.transcription")


class TranscriptionUnavailable(Exception):
    pass


@lru_cache
def _model():
    st = get_settings()
    if st.transcription_provider == "disabled":
        raise TranscriptionUnavailable("transcription disabled by configuration")
    try:
        from faster_whisper import WhisperModel  # optional dependency (requirements-ai.txt)
    except ImportError as e:
        raise TranscriptionUnavailable("faster-whisper is not installed") from e
    try:
        return WhisperModel(st.whisper_model, device="cpu", compute_type="int8", local_files_only=True)
    except Exception as e:
        raise TranscriptionUnavailable(f"whisper model '{st.whisper_model}' not available locally") from e


def status() -> dict:
    try:
        _model()
        return {"available": True, "provider": "faster-whisper", "model": get_settings().whisper_model}
    except TranscriptionUnavailable as e:
        return {"available": False, "provider": "faster-whisper", "reason": str(e)}


def transcribe(path: str, org_id: int | None = None, offset_sec: float = 0.0) -> list[dict]:
    """Returns segments [{start, end, text, language}]. Speakers are NOT identified (no diarization)."""
    model = _model()
    t0 = time.perf_counter()
    segments, info = model.transcribe(path, vad_filter=True)
    out = [{"start": s.start + offset_sec, "end": s.end + offset_sec, "text": s.text.strip(), "language": info.language}
           for s in segments if s.text.strip()]
    record_event("model_request", "transcription", org_id=org_id, latency_ms=(time.perf_counter() - t0) * 1000,
                 data={"model": get_settings().whisper_model, "segments": len(out)})
    return out
