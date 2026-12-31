"""Image generation and editing."""

from __future__ import annotations

import re

from fastapi import HTTPException, Request, status
from sqlmodel import select

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.models.chat import ChatSession, SessionKind
from app.models.user import User
from app.models.workspace import Artifact, ArtifactKind, StoredFile
from app.routers.sessions.common import _owned, router
from app.routers.sessions.drawings import _draw_chart, _draw_paper_figure, _figure_by_code
from app.routers.sessions.media import (
    _audit_media_boundary,
    _media_gate,
    _media_model,
    _MediaBoundary,
    _record_media,
    _refuse_media_off,
    _refuse_outside_boundary,
    _settle_helper,
    _settle_tally,
)
from app.routers.sessions.model_choice import _IMAGE_EDIT, _allowed_models, _strict_model
from app.routers.sessions.privacy import _require_egress_policy
from app.schemas.chat import ImageRequest
from app.schemas.workspace import ArtifactOut
from app.services import design as design_service
from app.services import design_templates, image_text, imagegen, paper_figure, usage_fields
from app.services import files as file_service
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services.credits import charge_for_image, has_headroom, settle
from app.services.workspace_context import design_for


@router.post("/{session_id}/images", response_model=list[ArtifactOut])
async def generate_images(
    session_id: str, payload: ImageRequest, user: CurrentUser, db: DbSession, request: Request
):
    """Makes pictures as artifacts, charged from reported usage."""
    session = await _owned(db, user, session_id)
    catalogue = await model_service.list_models()
    if payload.source_artifact_id or payload.source_file_id:
        return await _edit_image(session, payload, user, db, catalogue, request)
    await _refuse_media_off(session, SessionKind.image)
    boundary = await _media_gate(db, user, request, session, catalogue["models"],
                                 payload.prompt, asked=payload.model, prompt_only=True)
    if payload.style == "차트":
        # chart drawn from code: see `chart_code`
        return await _draw_chart(session, payload, user, db, catalogue, boundary, request)
    model = _media_model(
        user, catalogue["models"], kind="image", boundary=boundary,
        asked=payload.model or session.model or "",
        default=(catalogue.get("defaultModelByKind") or {}).get("image"),
    )
    if model is None:
        await _audit_media_boundary(user, request, session, boundary, refused=True)
        if not boundary.strict and _allowed_models(user, catalogue["models"], kind="image"):
            # pictures exist but the admin has not chosen which one draws
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="default_image_model_unset"
            )
        raise _refuse_outside_boundary(boundary, "image")
    paper = paper_figure.routes_here(payload.style, model)
    figure_chip = payload.style in paper_figure.STYLES and not payload.raw and not payload.figure
    if figure_chip and not paper:
        # a figure chip on an in-house picture model (or one the boundary moved there): shapes
        # drawn by code
        return await _figure_by_code(session, payload, user, db, request)
    await _audit_media_boundary(user, request, session, boundary)
    if not has_headroom(user, model):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="insufficient_credits"
        )

    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    base_url, api_key = await litellm_service.credentials_for(user)
    if paper and figure_chip:
        done = await _draw_paper_figure(
            session, payload, user, db, catalogue, boundary, model, base_url, api_key, request
        )
        if done is not None:
            return done
        # no layout could be planned: the usual code-drawn figure
        return await _figure_by_code(session, payload, user, db, request)
    # a retired image 서식 gives a plain picture; other ids refused
    if payload.template_id and not design_templates.is_retired_media(payload.template_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="design_template_not_found"
        )
    # An in-house model draws Hangul with wrong letters: the words in quotes are set on the
    # picture in a font instead, and the model is asked for a picture with no text.
    strings = (
        image_text.quoted_strings(boundary.text)
        if model.get("strictLocal") and not payload.raw and not payload.figure
        and payload.labels in ("auto", "ko") and payload.style != "없음"
        and payload.style not in imagegen.FIGURE_STYLES
        else []
    )
    overlay_lines: list[image_text.Line] = []
    # LM expands the prompt unless an edited one comes back (`raw`)
    planned = boundary.text
    labels = payload.labels
    planner: dict | None = None
    plan_usage: dict[str, int] = {}
    if strings:
        planner = _media_model(
            user, catalogue["models"], kind="chat", boundary=boundary,
            asked=session.model or "", default=catalogue.get("defaultChatModel"),
        )
        if planner is not None:
            planned, overlay_lines = await imagegen.plan_text_overlay(
                boundary.text, strings, model=str(planner["id"]), api_key=api_key,
                usage=plan_usage,
            )
        else:
            planned = image_text.without_quoted(boundary.text)
            overlay_lines = image_text.default_layout(strings)
        labels = "none"
    elif not payload.raw and payload.style != "없음":
        # same boundary as the picture; none inside it = drawn as asked
        planner = _media_model(
            user, catalogue["models"], kind="chat", boundary=boundary,
            asked=session.model or "", default=catalogue.get("defaultChatModel"),
        )
        if planner is not None:
            planned, plan_usage = await imagegen.plan(
                boundary.text,
                style=payload.style,
                labels=payload.labels,
                figure=payload.figure,
                model=str(planner["id"]),
                api_key=api_key,
            )
    if planner is not None:
        await _settle_helper(db, user, session, planner, plan_usage, reason="image.plan")
    composed = imagegen.compose_prompt(
        planned,
        aspect=payload.aspect,
        style=payload.style,
        design=design_service.image_clause(await design_for(db, user, session)),
        figure=payload.figure and planned == boundary.text,
        square_only=not imagegen.honours_aspect(str(model["id"])),
        labels=labels,
    )

    made: list[Artifact] = []
    charged = 0
    failure: str | None = None
    for _ in range(payload.count):
        try:
            image = await imagegen.generate(
                base_url=base_url,
                api_key=api_key,
                model=model["id"],
                prompt=composed,
                aspect=payload.aspect,
            )
        except imagegen.ImageError as exc:
            # images made before the failure kept and billed
            failure = str(exc)
            break
        if overlay_lines:
            image.data = image_text.overlay(image.data, overlay_lines)
            image.mime = "image/png"

        file_id, key = imagegen.store(user.id, image)
        db.add(
            StoredFile(
                id=file_id,
                user_id=user.id,
                origin="generated",
                session_id=session.id,
                name=f"{payload.prompt[:40] or 'image'}.png",
                mime=image.mime,
                size=len(image.data),
                storage_key=key,
                tokens=0,
            )
        )
        artifact = Artifact(
            user_id=user.id,
            session_id=session.id,
            project_id=session.project_id,
            kind=ArtifactKind.image,
            title=payload.prompt[:200] or "이미지",
            data={
                "kind": "image",
                "jobId": None,
                # as typed, without appended aspect/style
                "prompt": payload.prompt,
                "aspect": payload.aspect,
                # requested vs delivered ratio may differ
                "actualAspect": image.aspect,
                "width": image.width,
                "height": image.height,
                "style": payload.style,
                "labels": payload.labels,
                # sent to the model; resendable as `raw`
                "composedPrompt": composed,
                "seed": 0,
                "model": model["id"],
                "src": f"{settings.api_prefix}/files/{file_id}/content",
            },
        )
        db.add(artifact)
        made.append(artifact)
        charged += charge_for_image(model, image.input_tokens, image.output_tokens, image.cost_usd)

    if charged:
        settle(
            db,
            user,
            charged,
            reason="image.generate",
            session_id=session.id,
            model=model["id"],
            surface=session.kind.value,
        )
    _record_media(
        db,
        session,
        payload.prompt,
        made,
        model=model["id"],
        credits=charged,
        failed=failure is not None,
    )
    await db.commit()
    for artifact in made:
        await db.refresh(artifact)

    if not made:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=failure or "image_failed"
        )
    return [ArtifactOut.of(a) for a in made]


_IMAGE_FILE = re.compile(r"/files/([A-Za-z0-9_-]+)/content$")


def _image_file_id(artifact: Artifact) -> str | None:
    """The stored file an image artifact shows (`data.src`)."""
    match = _IMAGE_FILE.search(str((artifact.data or {}).get("src") or ""))
    return match.group(1) if match else None


async def _edit_source(
    db: DbSession, user: User, payload: ImageRequest
) -> tuple[StoredFile, Artifact | None]:
    """The picture an edit starts from, this account's own: its file, and the image artifact
    that shows it when there is one (a picture made here, found from the file box too)."""
    artifact: Artifact | None = None
    file_id = payload.source_file_id
    if payload.source_artifact_id:
        artifact = await db.get(Artifact, payload.source_artifact_id)
        if artifact is None or artifact.user_id != user.id or artifact.kind != ArtifactKind.image:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_source_not_found")
        file_id = _image_file_id(artifact)
    stored = await db.get(StoredFile, file_id) if file_id else None
    if stored is None or stored.user_id != user.id or not (stored.mime or "").startswith("image/"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_source_not_found")
    if artifact is None and stored.origin == "generated" and stored.session_id:
        shown = (
            await db.exec(
                select(Artifact).where(
                    Artifact.user_id == user.id,
                    Artifact.kind == ArtifactKind.image,
                    Artifact.session_id == stored.session_id,
                )
            )
        ).all()
        artifact = next((a for a in shown if _image_file_id(a) == stored.id), None)
    return stored, artifact


async def _next_version(db: DbSession, session: ChatSession, lineage: str) -> int:
    """The number the next picture of `lineage` gets; the source is 1 when it has none."""
    rows = (
        await db.exec(
            select(Artifact).where(
                Artifact.session_id == session.id, Artifact.kind == ArtifactKind.image
            )
        )
    ).all()
    numbers = [
        int((a.data or {}).get("editVersion") or 1)
        for a in rows
        if (a.data or {}).get("lineage") == lineage or a.id == lineage
    ]
    return max([1, *numbers]) + 1


async def _edit_image(
    session: ChatSession,
    payload: ImageRequest,
    user: User,
    db: DbSession,
    catalogue: dict,
    request: Request,
) -> list[ArtifactOut]:
    """Edit a given picture as told: a new image artifact linked to its source (`editOf`, `lineage`,
    `editVersion`); the source is kept. Only models that edit (`editsImages`) are used.

    The source leaves like an attachment: a person's own picture is internal material, and a
    strict-local conversation keeps it inside too. Kept inside, a strict-local editing model is
    picked for the turn; with none the edit is refused (`image_edit_strict_local`).
    """
    stored, source = await _edit_source(db, user, payload)
    internal = stored.origin != "generated" or bool((source.data or {}).get("internalSource")
                                                     if source is not None else False)
    policy = await _require_egress_policy()
    models = catalogue["models"]
    # a picture a self-hosted strict-local model drew never leaves for an outside editor,
    # whatever the organisation's internal-material rule says
    made_by = None
    if source is not None:
        made_by = model_service.find(models, str((source.data or {}).get("model") or ""))
    drawn_inside = made_by is not None and _strict_model(made_by)
    # a picture an outside model drew goes back out as its prompt did
    boundary = await _media_gate(
        db, user, request, session, models, payload.prompt, asked=payload.model,
        prompt_only=made_by is not None and not drawn_inside and not internal,
    )
    if drawn_inside:
        internal = True
        if not boundary.strict:
            boundary = _MediaBoundary(True, payload.prompt, "internal_data", [])
    if internal and not boundary.strict and policy.internal_data_strict_local:
        boundary = _MediaBoundary(True, payload.prompt, "internal_data", [])
    asked = payload.model or (session.model if session.kind == SessionKind.image else "") or ""
    asked_model = model_service.find(models, asked)
    editors = [m for m in models if m.get("editsImages")]
    # kept inside, `_media_model` takes only a strict-local editor: an asked picture model that
    # does not edit, or one outside, gives way to it
    model = _media_model(
        user, editors, kind=_IMAGE_EDIT, boundary=boundary, asked=asked,
        default=(catalogue.get("defaultModelByKind") or {}).get("image"),
    )
    if model is None or (
        not boundary.strict
        and asked_model is not None and "image" in asked_model.get("kinds", [])
        and not asked_model.get("editsImages")
    ):
        if boundary.strict:
            await _audit_media_boundary(user, request, session, boundary, refused=True)
            raise HTTPException(status.HTTP_409_CONFLICT, detail="image_edit_strict_local")
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="image_model_cannot_edit")
    await _audit_media_boundary(user, request, session, boundary)
    if not has_headroom(user, model):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="insufficient_credits"
        )
    try:
        picture = imagegen.source_image(file_service.read_blob(stored.storage_key))
    except (OSError, imagegen.ImageError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="image_source_unreadable"
        ) from exc
    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    base_url, api_key = await litellm_service.credentials_for(user)
    instruction = boundary.text
    if model.get("strictLocal"):
        planner = _media_model(
            user, catalogue["models"], kind="chat", boundary=boundary,
            asked=session.model or "", default=catalogue.get("defaultChatModel"),
        )
        if planner is not None:
            tally = usage_fields.open_tally()
            instruction = await imagegen.plan_edit(
                boundary.text, model=str(planner["id"]), api_key=api_key
            )
            await _settle_tally(db, user, session, catalogue, tally, reason="image.plan")
            await db.commit()
    composed = imagegen.edit_prompt(instruction)
    lineage = (
        str((source.data or {}).get("lineage") or source.id) if source is not None
        else f"file:{stored.id}"
    )
    try:
        image = await imagegen.generate(
            base_url=base_url, api_key=api_key, model=model["id"], prompt=composed,
            source=picture,
        )
    except imagegen.ImageError as exc:
        _record_media(db, session, payload.prompt, [], model=model["id"], failed=True,
                      media="image_edit")
        await db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    file_id, key = imagegen.store(user.id, image)
    db.add(
        StoredFile(
            id=file_id,
            user_id=user.id,
            origin="generated",
            session_id=session.id,
            name=f"{payload.prompt[:40] or 'image'}.png",
            mime=image.mime,
            size=len(image.data),
            storage_key=key,
            tokens=0,
        )
    )
    source_data = (source.data or {}) if source is not None else {}
    artifact = Artifact(
        user_id=user.id,
        session_id=session.id,
        project_id=session.project_id,
        kind=ArtifactKind.image,
        title=payload.prompt[:200] or "이미지",
        data={
            "kind": "image",
            "jobId": None,
            "prompt": payload.prompt,
            "aspect": source_data.get("actualAspect") or source_data.get("aspect") or image.aspect,
            "actualAspect": image.aspect,
            "width": image.width,
            "height": image.height,
            "style": "",
            "labels": "",
            "composedPrompt": composed,
            "seed": 0,
            "model": model["id"],
            "src": f"{settings.api_prefix}/files/{file_id}/content",
            # source picture, unchanged
            "editOf": {
                "artifactId": source.id if source is not None else None,
                "fileId": stored.id,
                "src": f"{settings.api_prefix}/files/{stored.id}/content",
                "name": stored.name,
            },
            "lineage": lineage,
            # not `version`: the artifact's own revision counter has that name
            "editVersion": await _next_version(db, session, lineage),
            "internalSource": internal,
        },
    )
    db.add(artifact)
    charged = charge_for_image(model, image.input_tokens, image.output_tokens, image.cost_usd)
    if charged:
        settle(
            db,
            user,
            charged,
            reason="image.edit",
            session_id=session.id,
            model=model["id"],
            surface=session.kind.value,
        )
    _record_media(db, session, payload.prompt, [artifact], model=model["id"], credits=charged,
                  media="image_edit")
    await db.commit()
    await db.refresh(artifact)
    return [ArtifactOut.of(artifact)]
