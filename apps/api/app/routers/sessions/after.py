"""After an answer: artifacts, memory, push."""

from __future__ import annotations

from sqlmodel import col, select

from app.core.db import SessionLocal
from app.models.chat import Message, Role, TurnFailure
from app.models.user import User
from app.routers.sessions.common import log
from app.routers.sessions.model_choice import _enrichment_model
from app.routers.sessions.steps import _memory_saved_step
from app.services import artifact_extract, governance, saturation
from app.services import auto_memory as auto_memory_service
from app.services import push as push_service
from app.services.credits import charge_for_tokens, settle


async def _store_artifacts(
    *,
    user_id: str,
    session_id: str,
    project_id: str,
    content: str,
    requested_artifacts: list[dict] | None = None,
    protect_privacy: bool = False,
    legacy_masking: bool = False,
    protected_values: frozenset[str] = frozenset(),
) -> str | None:
    """Artifacts the turn asked for; never raises; committed before the message."""
    masker = governance.mask_legacy if legacy_masking else governance.mask

    def at_rest(value: str) -> tuple[str, int]:
        # like the answer: user details and secrets out, public details in
        return masker(value, scope="answer", protected=set(protected_values))

    privacy_masker = at_rest if protect_privacy else None
    artifact_id: str | None = None
    async with SessionLocal() as db:
        try:
            # only files the model made with `create_artifact`; an answer's inline code block
            # is part of the answer, never an artifact of its own
            requested_id = await artifact_extract.store_requested(
                db,
                user_id=user_id,
                session_id=session_id,
                project_id=project_id,
                requests=requested_artifacts or [],
                masker=privacy_masker,
            )
            artifact_id = requested_id
            await db.commit()
        except Exception:  # noqa: BLE001
            log.exception("artifact extraction failed for session %s", session_id)
            return None
    return artifact_id


async def _enrich_memory(
    *,
    user_id: str,
    session_id: str,
    content: str,
    first_user_message: str,
    api_key: str,
    model: dict,
    auto_memory: bool,
    protect_privacy: bool = False,
    strict_local: bool = False,
    disable_fallbacks: bool = False,
    redact_logging: bool = False,
    legacy_masking: bool = False,
    message_id: str | None = None,
    protected_values: frozenset[str] = frozenset(),
) -> dict | None:
    """Auto-memory facts from a finished turn; never raises; own transaction after durability."""
    if not auto_memory:
        return None
    memory_step: dict | None = None
    async with SessionLocal() as db:
        user = await db.get(User, user_id)
        if user is None:
            return None
        masker = governance.mask_legacy if legacy_masking else governance.mask

        def at_rest(value: str) -> tuple[str, int]:
            return masker(value, scope="answer", protected=set(protected_values))

        privacy_masker = at_rest if protect_privacy else None
        try:
            enrichment = await _enrichment_model(
                model, strict_local=strict_local, disable_fallbacks=disable_fallbacks
            )
            written, spent = await auto_memory_service.extract(
                db,
                user,
                user_message=first_user_message,
                assistant_message=content,
                api_key=api_key,
                model=enrichment["id"],
                masker=privacy_masker,
                strict_local=strict_local,
                disable_fallbacks=disable_fallbacks,
                redact_logging=redact_logging,
            )
            if written:
                log.info("auto-memory wrote %d fact(s) for user %s", written, user.id)
                memory_step = _memory_saved_step(written)
                message = await db.get(Message, message_id) if message_id else None
                if message is not None:
                    message.steps = [*(message.steps or []), memory_step]
                    db.add(message)
            # charged whether or not a fact came out
            settle(
                db,
                user,
                charge_for_tokens(enrichment, spent["inputTokens"], spent["outputTokens"]),
                reason="chat.memory",
                session_id=session_id,
                model=enrichment["id"],
            )
            for row, cost in await saturation.charges({}, charge_for_tokens):
                settle(db, user, cost, reason="chat.memory", session_id=session_id,
                       model=row["id"])
        except Exception:  # noqa: BLE001
            log.exception("auto-memory failed for session %s", session_id)
            return None

        try:
            await db.commit()
        except Exception:  # noqa: BLE001
            log.exception("memory commit failed for session %s", session_id)
            return None
    return memory_step


async def _mark_unanswered(session_id: str) -> None:
    """Marks the latest unanswered question failed so a reload shows the failure and retry."""
    try:
        async with SessionLocal() as db:
            last = (await db.exec(
                select(Message).where(Message.session_id == session_id)
                .order_by(col(Message.created_at).desc()).limit(1)
            )).first()
            if last is not None and last.role is Role.user and last.failure is None:
                last.failure = TurnFailure.no_answer
                db.add(last)
                await db.commit()
    except Exception:  # noqa: BLE001 — the stream has already said it failed
        log.exception("could not mark the unanswered report turn in session %s", session_id)


#: an office-document turn shorter than this sends no notice
_PUSH_OFFICE_AFTER_SEC = 20.0


async def _push_answer(session_id: str, *, force_tool: str | None, office_made: list[str],
                       office_target: bool, failed: str | None, elapsed: float) -> None:
    """A chat turn is a long job when it ran deep research, or worked on an office document
    for a while (a one-word fix in an open document is no news)."""
    research = bool(force_tool) and force_tool.endswith(("__detailed_research",
                                                         "__quick_research"))
    if failed in ("stopped", "interrupted"):
        return
    if not research and elapsed < _PUSH_OFFICE_AFTER_SEC:
        return
    if office_made and not failed:
        await push_service.notify_session_job(session_id, "office", ok=True,
                                              artifact_id=office_made[-1])
    elif research or office_target:
        await push_service.notify_session_job(session_id, "research" if research else "office",
                                              ok=not failed)
