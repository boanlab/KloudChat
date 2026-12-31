"""Limits, boundary and charge of images, audio and drawings."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request, status
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import DbSession
from app.models.chat import ChatSession, SessionKind
from app.models.user import User, utcnow
from app.models.workspace import Artifact
from app.routers.sessions.common import _history
from app.routers.sessions.model_choice import (
    _IMAGE_EDIT,
    _allowed_models,
    _session_models,
    _strict_model,
)
from app.routers.sessions.privacy import (
    _audit_policy,
    _internal_data_present,
    _opened_files,
    _require_egress_policy,
)
from app.schemas.auth import Preferences
from app.services import chat as chat_service
from app.services import governance, saturation, settings_store
from app.services import models as model_service
from app.services.credits import charge_for_tokens, settle


@dataclass(slots=True)
class _MediaBoundary:
    """Where a picture, chart or figure call may go, and the text it may carry."""

    strict: bool
    text: str
    #: "" | strict_session | internal_data | mask_external | personal_data
    reason: str
    findings: list[governance.Finding]
    legacy_mask: bool = False

    def carry(self, text: str) -> str:
        """Another field of the same call, masked the same way."""
        if self.reason != "mask_external" or not text:
            return text
        masker = governance.mask_legacy if self.legacy_mask else governance.mask
        return masker(text)[0]


async def _media_boundary(
    db: DbSession, session: ChatSession, catalogue: list[dict], text: str, *,
    prompt_only: bool = False,
) -> _MediaBoundary:
    """The chat turn's egress rules for media calls, without the decision dialog.

    `prompt_only`: a chat's own picture or clip on a model the person picked. The conversation
    does not go along, so a strict-local chat model alone does not hold it inside; a local-only
    conversation, a project or a file does.
    """
    policy = await _require_egress_policy()
    current = model_service.find(_session_models(session, catalogue), session.model or "")
    if session.local_only or (current is not None and _strict_model(current)):
        if session.local_only or not prompt_only or session.kind is not SessionKind.chat \
                or _internal_data_present(session, None, await _opened_files(db, session),
                                          await _history(db, session.id)):
            return _MediaBoundary(True, text, "strict_session", [])
    if policy.internal_data_strict_local and _internal_data_present(
        session, None, await _opened_files(db, session), await _history(db, session.id)
    ):
        return _MediaBoundary(True, text, "internal_data", [])
    rows = (
        governance.findings({"prompt": text}, legacy=policy.pii_masking)
        if (policy.external_data_guard or policy.pii_masking)
        else []
    )
    if not rows:
        return _MediaBoundary(False, text, "", [])
    # no dialog on media calls: masked, as for reports and decks
    masked = _MediaBoundary(False, text, "mask_external", rows, policy.pii_masking)
    masked.text = masked.carry(text)
    return masked


async def _edit_boundary(
    db: DbSession,
    session: ChatSession | None,
    catalogue: list[dict],
    text: str,
) -> _MediaBoundary:
    """A document edit's egress: a media call's, but personal data stays strict-local (masking
    would leave placeholders in the document)."""
    if session is not None:
        boundary = await _media_boundary(db, session, catalogue, text)
    else:
        policy = await _require_egress_policy()
        rows = (
            governance.findings({"prompt": text}, legacy=policy.pii_masking)
            if (policy.external_data_guard or policy.pii_masking)
            else []
        )
        boundary = _MediaBoundary(False, text, "mask_external" if rows else "", rows)
    if boundary.reason == "mask_external":
        return _MediaBoundary(True, text, "personal_data", boundary.findings)
    return boundary


def _media_model(
    user: User,
    catalogue: list[dict],
    *,
    kind: str,
    boundary: _MediaBoundary,
    asked: str = "",
    default: str | None = None,
    defaults: tuple[str, ...] = (),
) -> dict | None:
    """Asked model, else the admin's `defaults` (`configured_defaults`); allowed only, strict-local
    when required.

    Never the cheapest: past the defaults a chat surface takes the first allowed model, a
    picture only when its default is outside the allowlist. A strict-local picture asked on an
    outside model goes to `strict_image_model`.
    """
    if default:
        defaults = (default, *defaults)
    usable = sorted(_allowed_models(user, catalogue, kind=kind), key=model_service.fallback_order)
    if boundary.strict:
        # a `local/` default or ask runs as itself, with no fallback to its twin
        usable = model_service.strict_choices(usable)
        if kind in ("image", _IMAGE_EDIT):
            return model_service.find(usable, asked or "") or model_service.strict_image_model(
                usable, Preferences.of(user).strict_image_model
            )
    for wanted in (asked, *defaults):
        found = model_service.find(usable, wanted or "")
        if found is not None:
            return found
    served = any(model_service.find(catalogue, wanted) for wanted in defaults)
    if kind not in model_service.CHAT_SURFACES and not served:
        return None
    return usable[0] if usable else None


def _refuse_unallowed(user: User, catalogue: list[dict], asked: str | None) -> None:
    """An explicitly asked model outside the account's allowlist is refused, not swapped."""
    allowed = set(user.allowed_models or [])
    if asked and allowed and asked not in allowed and model_service.find(catalogue, asked):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="model_not_allowed")


def _refuse_outside_boundary(boundary: _MediaBoundary, kind: str) -> HTTPException:
    """No model for this call: strict-local missing, or nothing allowed at all."""
    if boundary.strict:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="internal_data_requires_strict_local"
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={"image": "no_image_models", "av": "no_audio_models"}.get(kind, "no_chat_models"),
    )


async def _refuse_blocked(user: User, request: Request, policy, text: str) -> None:
    """Forbidden categories, before any write, key or model call."""
    if policy.intent_filter and (hit := governance.blocked_by(text, policy.blocked_categories)):
        await _audit_policy(user, request, "filter.blocked", hit)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"blocked_category:{hit}",
        )


async def _media_gate(
    db: DbSession, user: User, request: Request, session: ChatSession, catalogue: list[dict],
    text: str, *, asked: str | None = None, prompt_only: bool = False,
) -> _MediaBoundary:
    """A media call's pre-call policy, as a chat turn's: forbidden categories, an asked model
    on the allowlist, then the data boundary (strict-local or masked text)."""
    await _refuse_blocked(user, request, await _require_egress_policy(), text)
    _refuse_unallowed(user, catalogue, asked)
    return await _media_boundary(
        db, session, catalogue, text, prompt_only=prompt_only and bool(asked))


async def _refuse_media_off(session: ChatSession, kind: SessionKind) -> None:
    """A chat makes pictures and sound only while that feature is on."""
    if session.kind is SessionKind.chat and kind.value not in await settings_store.enabled_kinds():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="이 기능은 사용할 수 없습니다."
        )


async def _audit_media_boundary(
    user: User, request: Request, session: ChatSession | None, boundary: _MediaBoundary, *,
    refused: bool = False, surface: str = "media",
) -> None:
    """Media and edit calls kept inside, masked or refused leave the chat turn's trail."""
    if not boundary.reason or (boundary.reason == "strict_session" and not refused):
        return
    action = (
        "internal_data_requires_strict_local" if refused
        else "strict_local" if boundary.reason == "personal_data"
        else "internal_strict_local" if boundary.strict else boundary.reason
    )
    await _audit_policy(
        user,
        request,
        f"privacy.{action}",
        governance.DETECTOR_VERSION,
        metadata={
            "sessionId": session.id if session is not None else None,
            "surface": surface,
            "reason": boundary.reason,
            **governance.finding_metadata(boundary.findings),
        },
    )


def _record_media(
    db: DbSession,
    session: ChatSession,
    prompt: str,
    made: list[Artifact],
    *,
    model: str = "",
    credits: int = 0,
    failed: bool = False,
    media: str = "image",
) -> None:
    """Records a picture/clip turn as a user/assistant pair; partial batch keeps what arrived.
    `media` (`image`, `image_edit` or `av`) says what a retry makes."""
    if not session.title:
        session.title = chat_service.provisional_title(prompt)
    db.add(chat_service.media_prompt(
        session.id, prompt, media=media, unanswered=failed and not made))
    if made:
        db.add(
            chat_service.media_answer(
                session.id,
                [artifact.id for artifact in made],
                model=model,
                credits=credits,
                partial=failed,
                media=media,
            )
        )
        # only a media session's own work: elsewhere `artifact_id` is the document beside it
        if session.kind in (SessionKind.image, SessionKind.av):
            session.artifact_id = made[-1].id
    session.updated_at = utcnow()
    db.add(session)


async def _settle_helper(
    db: AsyncSession, user: User, session: ChatSession, model: dict, spent: dict[str, int],
    *, reason: str,
) -> None:
    """Charges a media helper's model call, and a twin's that answered it. Caller commits."""
    bill = [(model, charge_for_tokens(model, int(spent.get("inputTokens") or 0),
                                      int(spent.get("outputTokens") or 0))),
            *await saturation.charges({}, charge_for_tokens)]
    for row, cost in bill:
        settle(db, user, cost, reason=reason, session_id=session.id, model=row["id"],
               surface=session.kind.value)


async def _settle_tally(
    db: AsyncSession, user: User, session: ChatSession, catalogue: dict,
    tally: list[tuple[str, dict[str, int]]], *, reason: str,
) -> None:
    """Charges the helper calls noted since `usage_fields.open_tally`, each at its model's
    price. Caller commits."""
    for model_id, spent in tally:
        if (row := model_service.find(catalogue["models"], model_id)) is not None:
            await _settle_helper(db, user, session, row, spent, reason=reason)
    tally.clear()
