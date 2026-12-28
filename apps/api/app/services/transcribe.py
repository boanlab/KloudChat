"""Speech to text via KloudLLM's internal Whisper only (`/v1/audio/transcriptions`,
`settings.stt_model`, a `local/` model); audio never leaves the deployment, no fallback."""

from __future__ import annotations

import asyncio
import logging

import httpx

from app.core.config import settings
from app.services import settings_store, speech_presence

log = logging.getLogger(__name__)

_TIMEOUT = 180.0

MAX_BYTES = 25 * 1024 * 1024

#: prompt tail only: a long prompt can leave a short clip untranscribed
PROMPT_MAX = 120


class TranscribeError(RuntimeError):
    """Transcription failure; user-facing message. `code`: `no_sound` (empty upload),
    `no_speech` (Whisper heard nothing), `too_long`, `failed` (the speech server)."""

    def __init__(self, message: str, code: str = "failed") -> None:
        super().__init__(message)
        self.code = code


#: where the recording goes: `(LiteLLM root, KloudChat's application key)`
_Gateway = tuple[str, str]


async def _gateway() -> _Gateway | None:
    base, key = await settings_store.litellm_config()
    if not base or not key or not settings.stt_model.startswith("local/"):
        return None
    return base, key


async def available() -> bool:
    """Whether dictation can work: a gateway, and the catalogue serving `settings.stt_model`
    as a transcription model (else the microphone would show and fail)."""
    if await _gateway() is None:
        return False
    from app.services import models as model_service

    try:
        catalogue = await model_service.list_models()
    except Exception:  # noqa: BLE001 — no catalogue, no dictation
        return False
    return settings.stt_model in (catalogue.get("transcriptionModels") or [])


async def transcribe_with_duration(
    data: bytes, filename: str = "speech.webm", language: str | None = None, prompt: str = ""
) -> tuple[str, int]:
    """Transcript plus reported audio seconds (0 if unknown)."""
    gateway = await _ready(data)
    return await _transcribe_timed(gateway, data, filename, language, prompt)


async def transcribe(
    data: bytes,
    filename: str = "speech.webm",
    language: str | None = None,
    prompt: str = "",
) -> str:
    """Audio bytes to text; `language` None = auto, `prompt` = vocabulary hint."""
    gateway = await _ready(data)
    return await _transcribe_locally(gateway, data, filename, language, prompt)


async def _ready(data: bytes) -> _Gateway:
    """Where the recording goes, after the recording itself is checked."""
    if len(data) > MAX_BYTES:
        raise TranscribeError("녹음이 너무 깁니다. 짧게 나누어 녹음하세요.", "too_long")
    if not data:
        raise TranscribeError("녹음된 소리가 없습니다.", "no_sound")
    gateway = await _gateway()
    if gateway is None:
        raise TranscribeError(
            "내부 음성 인식(Whisper) 서버가 연결되지 않아 음성을 인식할 수 없습니다. "
            "녹음은 외부로 보내지 않습니다."
        )
    return gateway


#: expected languages; other detections retried pinned to `_HOME`
SPOKEN = ("ko", "en")

_HOME = "ko"


async def _transcribe_locally(
    gateway: _Gateway, data: bytes, filename: str, language: str | None = None, prompt: str = ""
) -> str:
    return (await _transcribe_timed(gateway, data, filename, language, prompt))[0]


async def _transcribe_timed(
    gateway: _Gateway, data: bytes, filename: str, language: str | None = None, prompt: str = ""
) -> tuple[str, int]:
    """`(text, audio seconds)` from Whisper (`None` language = auto-detect). Silence is never
    sent (Whisper writes "감사합니다." for it); only the active part is, and words placed in
    quiet stretches are dropped."""
    presence = await asyncio.to_thread(speech_presence.measure, data)
    if presence is not None:
        if not presence.spans:
            raise TranscribeError("인식된 음성이 없습니다.", "no_speech")
        data = presence.data
    body = await _whisper(gateway, data, filename, language, prompt)
    heard = str(body.get("language") or "").lower()[:2]
    if language is None and heard and heard not in SPOKEN:
        log.info("whisper heard %s; retrying pinned to %s", heard, _HOME)
        body = await _whisper(gateway, data, filename, _HOME, prompt)

    seconds = 0
    usage = body.get("usage") or {}
    if isinstance(usage, dict) and usage.get("type") == "duration":
        seconds = int(usage.get("seconds") or 0)
    elif isinstance(body.get("duration"), (int, float)):
        seconds = int(round(float(body["duration"])))
    text = _heard(body, presence)
    if not text and prompt.strip():
        # empty with a vocabulary hint: once more without it
        log.info("whisper returned no text with a prompt; retrying without it")
        body = await _whisper(gateway, data, filename, language)
        text = _heard(body, presence)
    if not text:
        raise TranscribeError("인식된 음성이 없습니다.", "no_speech")
    return text, seconds


def _heard(body: dict, presence: speech_presence.Presence | None) -> str:
    """The transcript, without the pieces Whisper placed where the recording was quiet."""
    text = str(body.get("text") or "").strip()
    segments = body.get("segments")
    if presence is None or not isinstance(segments, list) or not segments:
        return text
    kept = [
        str(s.get("text") or "").strip()
        for s in segments
        if isinstance(s, dict)
        and speech_presence.overlaps(
            presence.spans, float(s.get("start") or 0.0), float(s.get("end") or 0.0)
        )
    ]
    if len(kept) == len(segments):
        return text
    log.info("whisper wrote %d piece(s) over quiet; dropped", len(segments) - len(kept))
    return " ".join(k for k in kept if k).strip()


async def segments_of(
    data: bytes, filename: str = "piece.flac", language: str | None = None
) -> tuple[list[dict], str]:
    """A piece of a longer recording (`video_jobs`): Whisper's timed segments `{start, end,
    text}`, seconds from the piece's start, and the language heard. Silence gives no segments,
    not an error; any detected language stands (a whole piece is long enough to tell)."""
    if len(data) > MAX_BYTES:
        raise TranscribeError("녹음 조각이 너무 큽니다.")
    gateway = await _gateway()
    if gateway is None:
        raise TranscribeError("내부 음성 인식(Whisper) 서버가 연결되지 않았습니다.")
    body = await _whisper(gateway, data, filename, language, segments=True)
    heard = str(body.get("language") or language or "").lower()[:8]
    raw = body.get("segments")
    found: list[dict] = []
    if isinstance(raw, list):
        for segment in raw:
            if not isinstance(segment, dict):
                continue
            text = " ".join(str(segment.get("text") or "").split())
            if text:
                found.append({"start": segment.get("start") or 0.0,
                              "end": segment.get("end") or segment.get("start") or 0.0,
                              "text": text})
    if not found and (text := " ".join(str(body.get("text") or "").split())):
        # no timings from this server: the piece's text at the piece's start
        found = [{"start": 0.0, "end": float(body.get("duration") or 0.0), "text": text,
                  "whole": True}]
    return found, heard


async def _whisper(
    gateway: _Gateway, data: bytes, filename: str, language: str | None, prompt: str = "",
    *, segments: bool = False,
) -> dict:
    """One Whisper pass; `verbose_json` for the detected language."""
    base, key = gateway
    url = f"{base.rstrip('/')}/v1/audio/transcriptions"
    form: dict[str, str] = {"model": settings.stt_model, "response_format": "verbose_json"}
    if segments:
        form["timestamp_granularities[]"] = "segment"
    if language:
        form["language"] = language
    if prompt.strip():
        form["prompt"] = prompt.strip()[-PROMPT_MAX:]
    try:
        # a ten-minute piece of a long recording takes longer than a dictation
        async with httpx.AsyncClient(timeout=600.0 if segments else _TIMEOUT) as client:
            response = await client.post(
                url, files={"file": (filename, data, "application/octet-stream")}, data=form,
                headers={"Authorization": f"Bearer {key}"},
            )
    except httpx.HTTPError as exc:
        log.warning("whisper unreachable: %s", exc)
        raise TranscribeError("음성 인식 서버에 연결하지 못했습니다.") from exc
    if response.status_code >= 400:
        log.warning("whisper answered %s", response.status_code)
        raise TranscribeError("음성을 텍스트로 변환하지 못했습니다. 잠시 뒤 다시 시도하세요.")
    try:
        body = response.json()
    except ValueError:
        return {"text": response.text or ""}
    return body if isinstance(body, dict) else {}


__all__ = ["MAX_BYTES", "TranscribeError", "available", "segments_of", "transcribe"]
