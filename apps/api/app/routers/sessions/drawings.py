"""Diagrams, charts and paper figures."""

from __future__ import annotations

import re
import uuid

from fastapi import HTTPException, Request, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.models.chat import ChatSession
from app.models.user import User
from app.models.workspace import Artifact, ArtifactKind, StoredFile
from app.routers.sessions.common import _owned, log, router
from app.routers.sessions.media import (
    _audit_media_boundary,
    _media_boundary,
    _media_model,
    _MediaBoundary,
    _record_media,
    _refuse_outside_boundary,
    _refuse_unallowed,
    _settle_helper,
    _settle_tally,
)
from app.routers.sessions.model_choice import _allowed_models
from app.schemas.chat import (
    DiagramOut,
    DiagramRequest,
    FigureSuggestion,
    FigureSuggestRequest,
    ImageRequest,
)
from app.schemas.workspace import ArtifactOut
from app.services import chart_code, figures, imagegen, paper_figure, saturation, usage_fields
from app.services import diagram as diagram_service
from app.services import files as file_service
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services.credits import charge_for_image, charge_for_tokens, has_headroom, settle


@router.post("/{session_id}/figure-suggestion", response_model=FigureSuggestion)
async def suggest_figure(
    session_id: str,
    payload: FigureSuggestRequest,
    user: CurrentUser,
    db: DbSession,
    request: Request,
):
    """Proposes a figure caption and prompt; nothing drawn, the model call charged."""
    session = await _owned(db, user, session_id)
    catalogue = await model_service.list_models()
    said = "\n".join((payload.title or session.title or "", payload.about, payload.context))
    boundary = await _media_boundary(db, session, catalogue["models"], said)
    model = _media_model(
        user, catalogue["models"], kind="chat", boundary=boundary,
        asked=session.model or "", default=catalogue.get("defaultChatModel"),
    )
    if model is None:
        await _audit_media_boundary(user, request, session, boundary, refused=True)
        raise _refuse_outside_boundary(boundary, "chat")
    await _audit_media_boundary(user, request, session, boundary)
    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    _, api_key = await litellm_service.credentials_for(user)
    spent: dict[str, int] = {}
    saturation.open_ledger()
    figure = await figures.suggest(
        title=boundary.carry(payload.title or session.title or ""),
        about=boundary.carry(payload.about),
        context=boundary.carry(payload.context),
        model=str(model["id"]),
        api_key=api_key,
        look=payload.visual_style,
        usage=spent,
    )
    await _settle_helper(db, user, session, model, spent, reason="image.suggest")
    await db.commit()
    if figure is None:
        return FigureSuggestion(caption="", prompt="")
    return FigureSuggestion(
        caption=figure.caption,
        prompt=figure.prompt,
        figure=figure.figure,
        description=figure.description,
        style=figure.style,
    )


async def _figure_by_code(
    session: ChatSession, payload: ImageRequest, user: User, db: DbSession, request: Request
) -> list[ArtifactOut]:
    """A figure chip drawn as shapes by code (`write_diagram`), for a picture model that cannot
    draw it itself."""
    language = (
        "en"
        if re.search(
            r"이름표 언어\s*[:：]\s*영어|Label language\s*[:：]\s*English", payload.prompt, re.I
        )
        else "ko"
    )
    written = await write_diagram(
        session.id,
        DiagramRequest(
            description=payload.prompt, figure=paper_figure.STYLES[payload.style], language=language
        ),
        user,
        db,
        request,
    )
    return [written.artifact] if written.artifact else []


async def _draw_paper_figure(
    session: ChatSession,
    payload: ImageRequest,
    user: User,
    db: DbSession,
    catalogue: dict,
    boundary: _MediaBoundary,
    model: dict,
    base_url: str,
    api_key: str,
    request: Request,
) -> list[ArtifactOut] | None:
    """구조도·흐름도·개념도 on an outside picture model: a text model lists the labels and layout,
    the picture model draws one figure, a picture-reading model lists what it sees and code
    compares it with the labels; at most one redraw. `None` when no layout could be planned.
    Every call and every picture drawn is billed, a failed figure's too."""
    tally = usage_fields.open_tally()
    planner = _media_model(
        user,
        catalogue["models"],
        kind="chat",
        boundary=boundary,
        asked=session.model or "",
        default=catalogue.get("defaultChatModel"),
    )
    if planner is None:
        return None
    laid_out = await paper_figure.plan(
        boundary.text, style=payload.style, model=str(planner["id"]), api_key=api_key
    )
    if laid_out is None:
        await _settle_tally(db, user, session, catalogue, tally, reason="image.plan")
        await db.commit()
        return None
    seeing = [
        m
        for m in sorted(
            _allowed_models(user, catalogue["models"], kind="chat"),
            key=model_service.fallback_order,
        )
        if m.get("supportsVision")
    ]
    reader = planner if planner.get("supportsVision") else (seeing[0] if seeing else None)
    # a second pair of eyes for what the first reading calls wrong
    second = next((m for m in seeing if reader and m["id"] != reader["id"]), None)
    charged = 0
    try:
        result = await paper_figure.draw(
            laid_out,
            style=payload.style,
            aspect=payload.aspect,
            base_url=base_url,
            api_key=api_key,
            model=str(model["id"]),
            reader=str(reader["id"]) if reader else None,
            second_reader=str(second["id"]) if second else None,
        )
        await _settle_tally(db, user, session, catalogue, tally, reason="image.plan")
    except imagegen.ImageError as exc:
        await _settle_tally(db, user, session, catalogue, tally, reason="image.plan")
        _record_media(db, session, payload.prompt, [], model=model["id"], failed=True)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    for drawn in result.drawn:
        charged += charge_for_image(model, drawn.input_tokens, drawn.output_tokens, drawn.cost_usd)
    image = result.image
    file_id, key = imagegen.store(user.id, image)
    artifact_id = uuid.uuid4().hex
    db.add(
        StoredFile(
            id=file_id,
            user_id=user.id,
            origin="generated",
            session_id=session.id,
            # listed as an artifact, like a chart; its picture is not a file of its own
            copy_of=artifact_id,
            name=f"{payload.prompt[:40] or 'figure'}.png",
            mime=image.mime,
            size=len(image.data),
            storage_key=key,
            tokens=0,
        )
    )
    artifact = Artifact(
        id=artifact_id,
        user_id=user.id,
        session_id=session.id,
        project_id=session.project_id,
        kind=ArtifactKind.image,
        title=payload.prompt[:200] or "도식",
        data={
            "kind": "image",
            "jobId": None,
            "prompt": payload.prompt,
            "aspect": payload.aspect,
            "actualAspect": image.aspect,
            "width": image.width,
            "height": image.height,
            "style": payload.style,
            "labels": payload.labels,
            # sent to the picture model; resendable as `raw`
            "composedPrompt": result.prompt,
            # the labels the figure was asked to carry, and what the reading check found
            "paperFigure": {
                "kind": paper_figure.STYLES[payload.style],
                "labels": laid_out.labels,
                "checked": result.checked,
                "issues": result.issues,
                "drawn": len(result.drawn),
            },
            "seed": 0,
            "model": model["id"],
            "src": f"{settings.api_prefix}/files/{file_id}/content",
        },
    )
    db.add(artifact)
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
    _record_media(db, session, payload.prompt, [artifact], model=model["id"], credits=charged)
    await db.commit()
    await db.refresh(artifact)
    return [ArtifactOut.of(artifact)]


async def _draw_chart(
    session: ChatSession,
    payload: ImageRequest,
    user: User,
    db: DbSession,
    catalogue: dict,
    boundary: _MediaBoundary,
    request: Request,
) -> list[ArtifactOut]:
    """차트 style: LM-written matplotlib run in the sandbox; code kept as `composedPrompt`."""
    writer = _media_model(
        user, catalogue["models"], kind="chat", boundary=boundary,
        asked=session.model or "", default=catalogue.get("defaultChatModel"),
    )
    if writer is None:
        await _audit_media_boundary(user, request, session, boundary, refused=True)
        raise _refuse_outside_boundary(boundary, "chat")
    await _audit_media_boundary(user, request, session, boundary)
    if not has_headroom(user, writer):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="insufficient_credits"
        )
    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    _, api_key = await litellm_service.credentials_for(user)
    try:
        chart = await chart_code.draw(
            boundary.text,
            aspect=payload.aspect,
            model=str(writer["id"]),
            api_key=api_key,
            code=payload.prompt if payload.raw else None,
        )
    except chart_code.ChartError as exc:
        _record_media(db, session, payload.prompt, [], model=str(writer["id"]), failed=True)
        await _settle_helper(db, user, session, writer, exc.tokens, reason="image.generate")
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    image = imagegen.GeneratedImage(
        data=chart.png,
        mime="image/png",
        input_tokens=chart.input_tokens,
        output_tokens=chart.output_tokens,
    )
    image.width, image.height = imagegen._measure(chart.png)
    file_id, key = imagegen.store(user.id, image)
    chart_artifact_id = uuid.uuid4().hex
    db.add(
        StoredFile(
            id=file_id,
            user_id=user.id,
            origin="generated",
            session_id=session.id,
            # the chart is listed as an artifact; its picture is not a file of its own
            copy_of=chart_artifact_id,
            name=f"{payload.prompt[:40] or 'chart'}.png",
            mime="image/png",
            size=len(chart.png),
            storage_key=key,
            tokens=0,
        )
    )
    artifact = Artifact(
        id=chart_artifact_id,
        user_id=user.id,
        session_id=session.id,
        project_id=session.project_id,
        kind=ArtifactKind.image,
        title=(payload.prompt if not payload.raw else "차트")[:200] or "차트",
        data={
            "kind": "image",
            "jobId": None,
            "prompt": payload.prompt if not payload.raw else "차트",
            "aspect": payload.aspect,
            "actualAspect": image.aspect,
            "width": image.width,
            "height": image.height,
            "style": "차트",
            "labels": payload.labels,
            "engine": "matplotlib",
            "composedPrompt": chart.code,
            "seed": 0,
            "model": str(writer["id"]),
            "src": f"{settings.api_prefix}/files/{file_id}/content",
        },
    )
    db.add(artifact)
    charged = charge_for_tokens(writer, chart.input_tokens, chart.output_tokens)
    if charged:
        settle(
            db,
            user,
            charged,
            reason="image.chart",
            session_id=session.id,
            model=str(writer["id"]),
            surface=session.kind.value,
        )
    _record_media(db, session, payload.prompt, [artifact], model=str(writer["id"]), credits=charged)
    await db.commit()
    await db.refresh(artifact)
    return [ArtifactOut.of(artifact)]


@router.post("/{session_id}/diagrams", response_model=DiagramOut)
async def write_diagram(
    session_id: str,
    payload: DiagramRequest,
    user: CurrentUser,
    db: DbSession,
    request: Request,
):
    """Labelled figure as flowchart source drawn with deck-export shapes; 422 if not drawable."""
    session = await _owned(db, user, session_id)
    catalogue = await model_service.list_models()
    _refuse_unallowed(user, catalogue["models"], payload.model)
    boundary = await _media_boundary(db, session, catalogue["models"], payload.description)
    # `session.model` is a picture model here; chat model needed
    model = _media_model(
        user, catalogue["models"], kind="chat", boundary=boundary,
        asked=payload.model or session.model or "",
    )
    if model is None:
        await _audit_media_boundary(user, request, session, boundary, refused=True)
        if boundary.strict:
            raise _refuse_outside_boundary(boundary, "chat")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="no_models_available"
        )
    await _audit_media_boundary(user, request, session, boundary)
    if not has_headroom(user, model):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="insufficient_credits"
        )
    await litellm_service.ensure_key(user)
    if db.is_modified(user):
        db.add(user)
        await db.commit()
    _, api_key = await litellm_service.credentials_for(user)

    png: bytes | None = None
    failure = ""
    try:
        source, caption, usage, png = await diagram_service.draw_native(
            description=boundary.text,
            figure=payload.figure,
            model=model["id"],
            api_key=api_key,
            language=payload.language,
            wide=True,
        )
    except diagram_service.Undrawable as exc:
        # undrawable or no renderer: no picture, no browser fallback; writer tokens still charged
        log.warning("diagram not drawn: %s", exc.reason)
        source, caption, usage, failure = "", "", exc.usage, exc.reason
    except Exception as exc:  # noqa: BLE001 — the caller gets a reason, not a 500
        log.warning("diagram failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="diagram_failed"
        ) from exc

    charged = charge_for_tokens(
        model,
        int(usage.get("inputTokens") or usage.get("prompt_tokens") or 0),
        int(usage.get("outputTokens") or usage.get("completion_tokens") or 0),
    )
    if charged:
        settle(
            db,
            user,
            charged,
            reason="image.diagram",
            session_id=session.id,
            model=model["id"],
            surface=session.kind.value,
        )
    if png is None:
        if charged:
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="diagram_not_drawable" if failure == "not_drawable" else "diagram_unrendered",
        )
    width, height = _png_size(png)
    artifact = _store_figure(
        db, user, session, png=png, width=width, height=height, source=source,
        caption=caption, description=payload.description, figure=payload.figure,
        title=(caption or payload.description.split("\n")[0][:80]), model=str(model["id"]),
        renderer="pptx",
    )
    await db.commit()
    await db.refresh(artifact)
    return DiagramOut(
        source=source, caption=caption, model=model["id"], credits=charged,
        artifact=ArtifactOut.of(artifact),
    )


def _png_size(png: bytes) -> tuple[int, int]:
    """PNG width and height from its header; zeros if not a PNG."""
    if png[:8] != b"\x89PNG\r\n\x1a\n" or len(png) < 24:
        return 0, 0
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def _store_figure(
    db: AsyncSession,
    user: User,
    session: ChatSession,
    *,
    png: bytes,
    width: int,
    height: int,
    source: str,
    caption: str,
    description: str,
    figure: str,
    title: str,
    model: str,
    renderer: str = "",
) -> Artifact:
    """Drawn figure as image artifact with mermaid source; added, not committed."""
    file_id = uuid.uuid4().hex
    figure_id = uuid.uuid4().hex
    key = file_service.write_blob(user.id, file_id, "figure.png", png)
    title = (title or caption or "도식")[:200]
    db.add(
        StoredFile(
            id=file_id,
            user_id=user.id,
            origin="generated",
            session_id=session.id,
            # the diagram is listed as an artifact; its picture is not a file of its own
            copy_of=figure_id,
            name=f"{title[:40]}.png",
            mime="image/png",
            size=len(png),
            storage_key=key,
            tokens=0,
        )
    )
    artifact = Artifact(
        id=figure_id,
        user_id=user.id,
        session_id=session.id,
        project_id=session.project_id,
        kind=ArtifactKind.image,
        title=title,
        data={
            "kind": "image",
            "jobId": None,
            "prompt": description,
            "aspect": "16:9",
            "actualAspect": f"{width}:{height}",
            "width": width,
            "height": height,
            "style": "figure",
            "seed": 0,
            "model": model,
            "src": f"{settings.api_prefix}/files/{file_id}/content",
            # source is the artifact; PNG one rendering
            "figure": figure,
            "source": source,
            "caption": caption,
            **({"renderer": renderer} if renderer else {}),
        },
    )
    db.add(artifact)
    _record_media(db, session, description, [artifact], model=model, credits=0)
    return artifact
