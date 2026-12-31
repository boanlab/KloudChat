"""Audio generation."""

from __future__ import annotations

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.models.chat import SessionKind
from app.models.workspace import Artifact, ArtifactKind, StoredFile
from app.routers.sessions.common import _owned, router
from app.routers.sessions.media import (
    _audit_media_boundary,
    _media_gate,
    _record_media,
    _refuse_media_off,
    _refuse_outside_boundary,
)
from app.routers.sessions.model_choice import _allowed_models, _strict_model
from app.schemas.chat import AudioRequest
from app.schemas.workspace import ArtifactOut
from app.services import audiogen
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services.credits import charge_for_tokens, has_headroom, settle


@router.post("/{session_id}/audio", response_model=ArtifactOut)
async def generate_audio(
    session_id: str, payload: AudioRequest, user: CurrentUser, db: DbSession, request: Request
):
    """Makes one sound clip (speech or music) as an artifact."""
    session = await _owned(db, user, session_id)
    await _refuse_media_off(session, SessionKind.av)
    speech = payload.audio_kind == "narration"
    catalogue = await model_service.list_models()
    # asked, else the admin's audio default; none chosen: no silent pick
    default = (catalogue.get("defaultModelByKind") or {}).get("av") or ""
    if not payload.model and not default:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="default_audio_model_unset"
        )
    boundary = await _media_gate(
        db, user, request, session, catalogue["models"], payload.prompt, asked=payload.model,
        prompt_only=True,
    )

    def _fits(m: dict) -> bool:
        # narration: chat-audio models and models served at /audio/speech; music: Lyria
        if speech:
            return "gpt-audio" in m["id"] or bool(m.get("speechEndpoint"))
        return "lyria" in m["id"]

    usable = _allowed_models(user, catalogue["models"], kind="av")
    if boundary.strict:
        # nothing leaves: only self-hosted models, with no twin fallback
        usable = model_service.strict_choices(usable)
    model = model_service.find(usable, payload.model or default)
    swapped = False
    # model must match kind; mismatch = proxy 400
    if model is None or "av" not in model["kinds"] or not _fits(model):
        candidates = sorted(
            (m for m in usable if m["modality"] == "audio" and _fits(m)),
            key=model_service.fallback_order,
        )
        if not candidates:
            await _audit_media_boundary(user, request, session, boundary, refused=True)
            if boundary.strict:
                raise _refuse_outside_boundary(boundary, "av")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="no_audio_models"
            )
        model = candidates[0]
        swapped = True
    await _audit_media_boundary(user, request, session, boundary)

    # voices belong to the model: one it lacks is refused, never swapped for another
    voice = payload.voice
    if speech:
        voices = model.get("voices") or []
        if not voice or (swapped and voice not in voices):
            voice = audiogen.default_voice(model["id"])
        elif voices and voice not in voices:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="voice_not_in_model"
            )
    # an outside model gets the masked prompt; a strict-local one the person's own words
    prompt = payload.prompt if _strict_model(model) else boundary.carry(payload.prompt)
    if not has_headroom(user, model):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="insufficient_credits"
        )

    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    base_url, api_key = await litellm_service.credentials_for(user)

    try:
        if speech and model.get("speechEndpoint"):
            # the speech model drops what is past about four minutes: a long script in pieces
            audio = await audiogen.read_aloud(
                base_url=base_url, api_key=api_key, model=model["id"], text=prompt, voice=voice
            )
        else:
            audio = await audiogen.generate(
                base_url=base_url,
                api_key=api_key,
                model=model["id"],
                prompt=prompt,
                speech=speech,
                voice=voice,
                speech_endpoint=bool(model.get("speechEndpoint")),
                seconds=payload.seconds,
            )
    except audiogen.AudioError as exc:
        # prompt recorded even on failure
        _record_media(db, session, payload.prompt, [], failed=True, media="av")
        await db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    file_id, key = audiogen.store(user.id, audio)
    db.add(
        StoredFile(
            id=file_id,
            user_id=user.id,
            origin="generated",
            session_id=session.id,
            name=f"{payload.prompt[:40] or 'audio'}.{audio.extension}",
            mime=audio.mime,
            size=len(audio.data),
            storage_key=key,
            tokens=0,
        )
    )
    artifact = Artifact(
        user_id=user.id,
        session_id=session.id,
        project_id=session.project_id,
        kind=ArtifactKind.audio,
        title=payload.prompt[:200] or "오디오",
        data={
            "kind": "audio",
            "jobId": None,
            "prompt": payload.prompt,
            "audioKind": payload.audio_kind,
            "voice": voice if speech else "",
            "requestedSec": payload.seconds,
            "durationSec": audiogen.duration_seconds(audio),
            "model": model["id"],
            "transcript": audio.transcript,
            # flat placeholder; real waveform needs decoding
            "waveform": [],
            "src": f"{settings.api_prefix}/files/{file_id}/content",
        },
    )
    db.add(artifact)

    # Lyria: flat $0.04/song, 4 reported tokens; token billing reads as free
    charged = max(
        charge_for_tokens(model, audio.input_tokens, audio.output_tokens),
        int(model.get("creditPerCall") or 0),
    )
    if charged:
        settle(
            db,
            user,
            charged,
            reason="audio.generate",
            session_id=session.id,
            model=model["id"],
            surface=session.kind.value,
        )
    _record_media(db, session, payload.prompt, [artifact], model=model["id"], credits=charged,
                  media="av")
    await db.commit()
    await db.refresh(artifact)
    return ArtifactOut.of(artifact)
