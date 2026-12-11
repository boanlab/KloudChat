"""Speech for API keys, in the OpenAI shape: `/llm/v1/audio/transcriptions` (internal Whisper)
and `/llm/v1/audio/speech` (strict-local speech models). Nothing goes to an outside model: the
recording and the text stay inside the deployment, whatever model the caller names."""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.core.db import SessionLocal
from app.routers import speak
from app.routers.llm import _openai_error
from app.services import audiogen, super_api
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services import transcribe as transcribe_service
from app.services.credits import charge_for_tokens, has_headroom, record_units, settle

log = logging.getLogger(__name__)

router = APIRouter(prefix="/llm", tags=["llm"], include_in_schema=False)

#: characters read in one request; a longer text is refused, not cut
SPEECH_INPUT_MAX = 2000
#: the transcript shapes this server gives (no subtitles: Whisper here gives no timings to keep)
_TEXT_FORMATS = ("json", "text", "verbose_json")


class SpeechRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    input: str = Field(min_length=1)
    voice: str = ""
    response_format: str = "wav"


async def _caller(request: Request):
    """The key's account, or None (no key, an unknown one, or an account that cannot sign in).
    Asked afresh each time: these calls run under the account's own gateway key, so a revoked
    key would otherwise pass until the owner cache expires."""
    return await super_api.caller_of(
        super_api.bearer_of(request.headers.get("authorization", "")), fresh=True
    )


def _no_key() -> JSONResponse:
    return _openai_error(401, "invalid_api_key", "A valid API key is required.")


@router.post("/v1/audio/transcriptions")
@router.post("/audio/transcriptions")
async def transcriptions(
    request: Request,
    file: UploadFile = File(...),
    model: str = Form(...),
    language: str | None = Form(None),
    prompt: str = Form("", max_length=500),
    response_format: str = Form("json"),
) -> Response:
    """Audio → text by the internal Whisper; the recording is not kept. Any Whisper name is
    accepted (`whisper-1` as the OpenAI SDK sends it); another model is refused."""
    user = await _caller(request)
    if user is None:
        return _no_key()
    if "whisper" not in model.lower():
        return _openai_error(
            404, "model_not_found",
            f"The model `{model}` does not exist. Speech is transcribed by the internal "
            "Whisper only (model `whisper-1`).",
        )
    if response_format not in _TEXT_FORMATS:
        return _openai_error(
            400, "unsupported_response_format",
            f"response_format must be one of {', '.join(_TEXT_FORMATS)}.",
        )
    if not await transcribe_service.available():
        return _openai_error(503, "stt_unavailable", "Speech recognition is not set up here.")
    pinned = language if language in transcribe_service.SPOKEN else None
    data = await file.read()
    try:
        text, seconds = await transcribe_service.transcribe_with_duration(
            data, file.filename or "speech.webm", pinned, prompt
        )
    except transcribe_service.TranscribeError as exc:
        if exc.code == "no_speech":
            # nothing said is an empty transcript to a program, as from OpenAI
            text, seconds = "", 0
        elif exc.code == "failed":
            return _openai_error(502, "stt_failed", str(exc))
        else:
            return _openai_error(
                413 if exc.code == "too_long" else 400, exc.code, str(exc)
            )
    if seconds:
        async with SessionLocal() as db:
            user = await db.merge(user)
            record_units(
                db, user, reason="api.transcribe", model="whisper", units=seconds,
                unit="seconds", surface="api",
            )
            await db.commit()
    if response_format == "text":
        return PlainTextResponse(text)
    if response_format == "verbose_json":
        return JSONResponse({"task": "transcribe", "duration": seconds, "text": text})
    return JSONResponse({"text": text})


@router.post("/v1/audio/speech")
@router.post("/audio/speech")
async def speech(payload: SpeechRequest, request: Request) -> Response:
    """Text → WAV by a strict-local speech model the account may use; the clip is not kept."""
    user = await _caller(request)
    if user is None:
        return _no_key()
    if payload.response_format != "wav":
        return _openai_error(
            400, "unsupported_response_format", "Only response_format `wav` is offered."
        )
    if len(payload.input) > SPEECH_INPUT_MAX:
        return _openai_error(
            400, "input_too_long",
            f"input is longer than {SPEECH_INPUT_MAX} characters; send it in parts.",
        )
    catalogue = await model_service.list_models()
    usable = speak.speech_models(user, catalogue)
    model = model_service.find(usable, payload.model)
    if model is None:
        offered = ", ".join(f"`{m['id']}`" for m in usable) or "none"
        return _openai_error(
            404, "model_not_found",
            f"The model `{payload.model}` is not a strict-local speech model this key may use "
            f"(offered: {offered}).",
        )
    if not speak.take_turn(user.id):
        return _openai_error(429, "rate_limit_exceeded", "Too many speech requests; wait a minute.")
    account = user.id
    try:
        if not has_headroom(user, model):
            return _openai_error(402, "insufficient_credits", "Not enough credits left.")
        voices = model.get("voices") or []
        voice = payload.voice if payload.voice in voices else audiogen.default_voice(model["id"])
        async with SessionLocal() as db:
            user = await db.merge(user)
            await litellm_service.ensure_key(user)
            if db.is_modified(user):
                db.add(user)
                await db.commit()
            # the account's own gateway key, as in the app: the issued key's calls are read back
            # from the gateway's logs, and this one is settled here, so nothing counts twice
            base_url, api_key = await litellm_service.credentials_for(user)
            try:
                audio = await audiogen.read_aloud(
                    base_url=base_url, api_key=api_key, model=model["id"], text=payload.input,
                    voice=voice,
                )
            except audiogen.AudioError as exc:
                return _openai_error(502, "tts_failed", str(exc))
            charged = max(
                charge_for_tokens(model, audio.input_tokens, audio.output_tokens),
                int(model.get("creditPerCall") or 0),
            )
            if charged:
                settle(db, user, charged, reason="api.speech", model=model["id"], surface="api")
            else:
                record_units(
                    db, user, reason="api.speech", model=model["id"],
                    units=audiogen.duration_seconds(audio), unit="seconds", surface="api",
                )
            await db.commit()
    finally:
        speak.end_turn(account)
    return Response(
        content=audio.data, media_type=audio.mime, headers={"Cache-Control": "no-store"}
    )
