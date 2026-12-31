"""Branching a conversation and handing it over to another surface."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta

from fastapi import HTTPException, status
from sqlmodel import col, select

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.models.chat import ChatSession, Message, Role, SessionKind, owned_by
from app.models.workspace import Agent as WorkspaceAgent
from app.models.workspace import Artifact, StoredFile
from app.routers.sessions.attachments import _owned_attachments
from app.routers.sessions.claims import _STOPPING
from app.routers.sessions.common import _history, _owned, router
from app.routers.sessions.crud import _validate_session_links
from app.routers.sessions.model_choice import _personal_pick
from app.schemas.chat import HandoffIn, HandoffOut, MessageForkOut, SessionOut
from app.schemas.workspace import FileOut
from app.services import files as file_service
from app.services import ocr_jobs, settings_store, video_jobs


def _fork_attachment_ids(messages: list[Message]) -> list[str]:
    ids = []
    seen = set()
    for message in messages:
        for metadata in message.attachments or []:
            file_id = metadata.get("id") if isinstance(metadata, dict) else None
            if not isinstance(file_id, str) or not file_id:
                raise HTTPException(status_code=404, detail="attachment_not_found")
            if file_id not in seen:
                ids.append(file_id)
                seen.add(file_id)
    return ids


@router.post(
    "/{session_id}/messages/{message_id}/fork",
    response_model=MessageForkOut,
    status_code=status.HTTP_201_CREATED,
)
async def fork_message(session_id: str, message_id: str, user: CurrentUser, db: DbSession):
    """Copies the prefix before a user message, without generation or prior consent."""
    source = (
        await db.exec(
            select(ChatSession)
            .where(ChatSession.id == session_id, owned_by(user.id))
            .with_for_update()
        )
    ).first()
    if source is None:
        raise HTTPException(status_code=404, detail="session_not_found")
    if source.kind is not SessionKind.chat:
        raise HTTPException(status_code=422, detail="fork_chat_only")
    history = await _history(db, source.id)
    at = next((i for i, row in enumerate(history) if row.id == message_id), None)
    if at is None:
        raise HTTPException(status_code=404, detail="fork_target_not_found")
    target = history[at]
    if target.role is not Role.user:
        raise HTTPException(status_code=422, detail="fork_user_message_required")
    # trailing unanswered question also catches a stream on another replica
    unanswered = history[-1].role is Role.user and history[-1].failure is None
    if source.pending or _STOPPING.get(source.id) or unanswered:
        raise HTTPException(status_code=409, detail="session_busy")
    if "chat" not in await settings_store.enabled_kinds():
        raise HTTPException(status_code=403, detail="이 기능은 사용할 수 없습니다.")
    await _validate_session_links(
        db, user, source.kind, project_id=source.project_id, agent_id=source.agent_id
    )

    prefix = history[:at]
    prefix_files = _fork_attachment_ids(prefix)
    prefix_file_ids = set(prefix_files)
    target_file_ids = _fork_attachment_ids([target])
    file_ids = list(dict.fromkeys([*prefix_files, *target_file_ids]))
    uploads, _metadata = await _owned_attachments(db, user, file_ids)
    artifact_ids = list(dict.fromkeys(
        artifact_id for message in prefix for artifact_id in (message.artifact_ids or [])
    ))
    artifacts = (
        (
            await db.exec(
                select(Artifact).where(
                    col(Artifact.id).in_(artifact_ids), Artifact.user_id == user.id
                )
            )
        ).all()
        if artifact_ids else []
    )
    if len(artifacts) != len(artifact_ids):
        raise HTTPException(status_code=404, detail="artifact_not_found")

    # bound the whole fork before creating any row or blob
    copied_bytes = 0
    for item in [*uploads, *artifacts]:
        if not item.storage_key:
            continue
        try:
            copied_bytes += file_service.blob_size(item.storage_key)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="attachment_not_found") from None
        if copied_bytes > settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(
                status_code=413, detail=f"fork_files_too_large_{settings.max_upload_mb}mb"
            )

    branch = ChatSession(
        user_id=user.id, kind=SessionKind.chat,
        title=f"{source.title[:190]} (편집)" if source.title else "",
        project_id=source.project_id, agent_id=source.agent_id, model=source.model,
        reasoning_mode=source.reasoning_mode,
        render_template_id=source.render_template_id, local_only=source.local_only,
        internal_data=source.internal_data,
    )
    copied_files: dict[str, StoredFile] = {}
    copied_artifacts: dict[str, Artifact] = {}
    copied_messages: list[Message] = []
    new_keys: list[str] = []
    try:
        for stored in uploads:
            copied = StoredFile(
                user_id=user.id, session_id=branch.id if stored.id in prefix_file_ids else None,
                name=stored.name, size=stored.size, mime=stored.mime, text=stored.text,
                tokens=stored.tokens, error=stored.error, source_url=stored.source_url,
                origin=stored.origin, media=deepcopy(stored.media),
                form_profile=deepcopy(stored.form_profile),
                # still being read: read again for the copy
                ocr_state="queued" if stored.ocr_state in ocr_jobs.OPEN_STATES
                else stored.ocr_state,
                ocr_total=stored.ocr_total, ocr_review=stored.ocr_review,
                ocr_done=0 if stored.ocr_state in ocr_jobs.OPEN_STATES else stored.ocr_done,
                media_state="queued" if stored.media_state in ("queued", "running")
                else stored.media_state,
            )
            if stored.storage_key:
                copied.storage_key = file_service.copy_blob(
                    user.id, copied.id, copied.name, stored.storage_key
                )
                new_keys.append(copied.storage_key)
            copied_files[stored.id] = copied
        for artifact in artifacts:
            copied = Artifact(
                user_id=user.id, session_id=branch.id, project_id=branch.project_id,
                kind=artifact.kind, title=artifact.title, data=deepcopy(artifact.data),
            )
            if artifact.storage_key:
                copied.storage_key = file_service.copy_blob(
                    user.id, copied.id, copied.title or "artifact", artifact.storage_key
                )
                new_keys.append(copied.storage_key)
            copied_artifacts[artifact.id] = copied
        prior_time = None
        for message in prefix:
            created = message.created_at
            if prior_time is not None and created <= prior_time:
                created = prior_time + timedelta(microseconds=1)
            prior_time = created
            attachments = [
                {**deepcopy(item), "id": copied_files[item["id"]].id}
                for item in message.attachments or []
            ] or None
            copied_messages.append(Message(
                session_id=branch.id, role=message.role, content=message.content,
                attachments=attachments, model=message.model, failure=message.failure,
                # keeps the branch inside (`_internal_data_present`)
                routing=deepcopy(message.routing)
                if (message.routing or {}).get("action") == "internal_strict_local"
                or (message.routing or {}).get("media") else None,
                started_from=deepcopy(message.started_from), created_at=created,
                artifact_ids=[copied_artifacts[key].id for key in message.artifact_ids or []]
                or None,
            ))
        output = MessageForkOut(
            session=SessionOut.of(branch, copied_messages),
            attachments=[FileOut.of(copied_files[key]) for key in target_file_ids],
            attachment_id_map={key: copied_files[key].id for key in target_file_ids},
        )
        for row in [branch, *copied_files.values(), *copied_artifacts.values(), *copied_messages]:
            db.add(row)
        await db.commit()
    except BaseException as exc:
        try:
            await db.rollback()
        finally:
            for key in new_keys:
                file_service.delete_blob(key)
        if isinstance(exc, FileNotFoundError):
            raise HTTPException(status_code=404, detail="attachment_not_found") from None
        raise
    if any(copied.ocr_state == "queued" for copied in copied_files.values()):
        ocr_jobs.wake()
    if any(copied.media_state == "queued" for copied in copied_files.values()):
        video_jobs.wake()
    return output


#: Conversation chars carried into a document; tail kept.
_HANDOFF_CHARS = 30_000
#: Conversation files carried along, most recent last.
_HANDOFF_FILES = 8
_HANDOFF_ROLE = {Role.user: "사용자", Role.assistant: "답변"}


def handoff_transcript(messages: list[Message]) -> str:
    """Conversation as plain text for the document writer; oldest turns cut first."""
    turns = [
        f"[{_HANDOFF_ROLE[m.role]}]\n{m.content.strip()}"
        for m in messages
        if m.role in _HANDOFF_ROLE and m.failure is None and (m.content or "").strip()
    ]
    kept: list[str] = []
    used = 0
    for turn in reversed(turns):
        if kept and used + len(turn) > _HANDOFF_CHARS:
            break
        kept.append(turn[-_HANDOFF_CHARS:])
        used += len(turn) + 2
    return "\n\n".join(reversed(kept))


@router.post(
    "/{session_id}/handoff",
    response_model=HandoffOut,
    status_code=status.HTTP_201_CREATED,
)
async def handoff_session(
    session_id: str, payload: HandoffIn, user: CurrentUser, db: DbSession
):
    """Opens a report/slides session from a chat, keeping agent, project and files."""
    source = await _owned(db, user, session_id)
    if source.kind is not SessionKind.chat:
        raise HTTPException(status_code=422, detail="handoff_from_chat_only")
    kind = SessionKind(payload.kind)
    if kind.value not in await settings_store.enabled_kinds():
        raise HTTPException(status_code=403, detail="이 기능은 사용할 수 없습니다.")
    await _validate_session_links(
        db, user, kind, project_id=source.project_id, agent_id=source.agent_id
    )
    agent = await db.get(WorkspaceAgent, source.agent_id) if source.agent_id else None
    history = await _history(db, source.id)
    earlier = list(dict.fromkeys(
        str(item["id"])
        for message in history
        for item in message.attachments or []
        if isinstance(item, dict) and item.get("id")
    ))[-_HANDOFF_FILES:]
    carried = (
        (
            await db.exec(
                select(StoredFile).where(
                    col(StoredFile.id).in_(earlier), StoredFile.user_id == user.id
                )
            )
        ).all()
        if earlier else []
    )
    by_id = {row.id: row for row in carried}
    # the document starts as any new one would; an agent's own model keeps it on that model
    handoff_model = "" if agent is not None and agent.model else _personal_pick(user, kind)
    target = ChatSession(
        user_id=user.id,
        kind=kind,
        project_id=source.project_id,
        agent_id=source.agent_id,
        model=handoff_model,
        local_only=source.local_only,
        internal_data=source.internal_data,
    )
    files: list[StoredFile] = []
    key = ""
    if text := handoff_transcript(history):
        record = StoredFile(
            user_id=user.id,
            session_id=target.id,
            origin="generated",
            name="대화 기록.txt",
            mime="text/plain",
            text=text,
            tokens=file_service.estimate_tokens(text),
        )
        data = text.encode()
        record.size = len(data)
        key = record.storage_key = file_service.write_blob(user.id, record.id, record.name, data)
        files.append(record)
    try:
        db.add(target)
        for row in files:
            db.add(row)
        await db.commit()
    except BaseException:
        await db.rollback()
        if key:
            file_service.delete_blob(key)
        raise
    await db.refresh(target)
    files.extend(by_id[file_id] for file_id in earlier if file_id in by_id)
    fitting = {SessionKind.report: ("hwp", "docx"), SessionKind.slides: ("pptx",)}
    return HandoffOut(
        session=SessionOut.of(target, []), attachments=[FileOut.of(f) for f in files],
        output_format=(payload.output_format
                       if payload.output_format in fitting.get(kind, ()) else None),
    )
