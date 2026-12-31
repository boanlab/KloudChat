"""List, read, create, change and delete conversations."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Query, Request, status
from sqlalchemy import func
from sqlmodel import col, delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.deps import CurrentUser, DbSession
from app.models.chat import ChatSession, Message, SessionKind, owned_by
from app.models.user import User, UserRole, utcnow
from app.models.workspace import Agent as WorkspaceAgent
from app.models.workspace import AgentVisibility, Artifact, ArtifactVersion, Project, StoredFile
from app.routers.sessions.agent_drafts import _resolved_template_id
from app.routers.sessions.attachments import _listed, _worth_listing
from app.routers.sessions.claims import fire_stop_locally
from app.routers.sessions.common import _history, _owned, router
from app.routers.sessions.model_choice import _personal_pick, _stored_reasoning
from app.routers.workspace import delete_session_files, forget_session_files, reindex_session_files
from app.schemas.chat import (
    MessageOut,
    SessionBulkDelete,
    SessionCreate,
    SessionMade,
    SessionOut,
    SessionPage,
    SessionPatch,
    made_from_artifacts,
    snippet,
)
from app.services import audit as audit_service
from app.services import (
    index_cleanup,
    message_links,
    office_doc,
    settings_store,
    starter,
    stop_signal,
    user_templates,
)


async def _validate_session_links(
    db: DbSession,
    user: User,
    kind: SessionKind,
    *,
    project_id: str | None,
    agent_id: str | None,
) -> None:
    if project_id:
        project = await db.get(Project, project_id)
        if project is None or project.user_id != user.id:
            raise HTTPException(status_code=404, detail="project_not_found")
    if agent_id:
        agent = await db.get(WorkspaceAgent, agent_id)
        allowed = agent is not None and (
            agent.owner_id == user.id or agent.visibility == AgentVisibility.org
        )
        if not allowed:
            raise HTTPException(status_code=404, detail="agent_not_found")
        if not agent.enabled:
            raise HTTPException(status_code=422, detail="agent_disabled")
        if agent.kinds and kind.value not in agent.kinds:
            raise HTTPException(status_code=422, detail="agent_kind_mismatch")


@router.get("", response_model=list[SessionOut])
async def list_sessions(
    user: CurrentUser,
    db: DbSession,
    kind: SessionKind | None = None,
    project_id: str | None = None,
    limit: int | None = Query(None, ge=1, le=500),
):
    """Pinned first, then most recently touched; `limit`: every pinned row plus at most that
    many others, the listing rule applied in SQL first so the cut is never short."""
    query = select(ChatSession).where(owned_by(user.id))
    if kind is not None:
        query = query.where(ChatSession.kind == kind)
    if project_id is not None:
        query = query.where(ChatSession.project_id == project_id)
    if limit is not None:
        query = query.where(_listed(user.id))
        recent = (col(ChatSession.updated_at).desc(), col(ChatSession.id).desc())
        pinned = (await db.exec(
            query.where(col(ChatSession.pinned).is_(True)).order_by(*recent))).all()
        rest = (await db.exec(
            query.where(col(ChatSession.pinned).is_(False)).order_by(*recent).limit(limit)
        )).all()
        rows = [*pinned, *rest]
        previews = await _previews(db, [s.id for s in rows])
    else:
        # pinned first, then most recently touched
        query = query.order_by(col(ChatSession.pinned).desc(), col(ChatSession.updated_at).desc())
        rows = (await db.exec(query)).all()
        ids = [s.id for s in rows]
        previews = await _previews(db, ids)
        # absent from `_previews` = no messages
        rows = _worth_listing(rows, {sid for sid in ids if sid not in previews})
    ids = [s.id for s in rows]
    # media answer: artifact, empty body
    made = await _made(db, [sid for sid in ids if not previews.get(sid, (None, 0))[0]])
    return [
        SessionOut.of(
            s,
            preview=previews.get(s.id, (None, 0))[0],
            message_count=previews.get(s.id, (None, 0))[1],
            made=made.get(s.id),
        )
        for s in rows
    ]


#: Conversations per 대화 기록 page.
HISTORY_PAGE = 50


@router.get("/paged", response_model=SessionPage)
async def page_sessions(
    user: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1, le=100_000),
    size: int = Query(HISTORY_PAGE, ge=1, le=200),
):
    """대화 기록 page, newest first; `_worth_listing` rule in SQL for the count."""
    listed = _listed(user.id)
    total = int((await db.exec(select(func.count()).select_from(ChatSession).where(listed))).one())
    last = max(1, -(-total // size))
    page = min(page, last)
    rows = (
        await db.exec(
            select(ChatSession)
            .where(listed)
            .order_by(col(ChatSession.updated_at).desc(), col(ChatSession.id))
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()
    return SessionPage(items=[SessionOut.of(s) for s in rows], total=total, page=page, size=size)


async def _previews(db: DbSession, session_ids: list[str]) -> dict[str, tuple[str | None, int]]:
    """`{session_id: (latest snippet, message count)}`; absent when no messages."""
    if not session_ids:
        return {}
    counts = dict(
        (
            await db.exec(
                select(Message.session_id, func.count())
                .where(col(Message.session_id).in_(session_ids))
                .group_by(col(Message.session_id))
            )
        ).all()
    )
    # DISTINCT ON: newest row per conversation; Postgres-only
    latest = (
        await db.exec(
            select(Message.session_id, Message.content)
            .where(col(Message.session_id).in_(session_ids))
            .order_by(col(Message.session_id), col(Message.created_at).desc())
            .distinct(col(Message.session_id))
        )
    ).all()
    return {sid: (snippet(content), counts.get(sid, 0)) for sid, content in latest}


async def _made(db: DbSession, session_ids: list[str]) -> dict[str, SessionMade]:
    """`{session_id: product}` for sessions without message text (pictures, clips)."""
    if not session_ids:
        return {}
    rows = (
        await db.exec(
            select(Artifact.session_id, Artifact.kind, Artifact.data)
            .where(col(Artifact.session_id).in_(session_ids))
            .order_by(col(Artifact.session_id), col(Artifact.created_at).desc())
        )
    ).all()
    by_session: dict[str, list[tuple[str, dict | None]]] = {}
    for session_id, kind, data in rows:
        if session_id is not None:
            by_session.setdefault(session_id, []).append((str(kind), data))
    summarised = {sid: made_from_artifacts(made) for sid, made in by_session.items()}
    return {sid: made for sid, made in summarised.items() if made is not None}


@router.get("/{session_id}", response_model=SessionOut)
async def get_session(session_id: str, user: CurrentUser, db: DbSession):
    session = await _owned(db, user, session_id)
    history = await _history(db, session_id)
    made = {} if any(m.content for m in history) else await _made(db, [session_id])
    links = await message_links.run_links(db, session_id)
    out = SessionOut.of(session, history, made=made.get(session_id), links=links)
    if out.artifact_id is None and session.kind == SessionKind.chat:
        # reopen on the newest office document when the record is missing
        out.artifact_id = await office_doc.newest(db, session_id)
    return out


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(payload: SessionCreate, user: CurrentUser, db: DbSession):
    if payload.id and (existing := await db.get(ChatSession, payload.id)) is not None:
        # a retried first send finds its conversation; another account's id is refused
        if existing.user_id != user.id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_id_taken")
        return SessionOut.of(existing, [])
    agent = await db.get(WorkspaceAgent, payload.agent_id) if payload.agent_id else None
    if agent is not None and agent.owner_id != user.id and agent.visibility != AgentVisibility.org:
        agent = None
    # explicit kind wins, else agent's surface
    if "kind" not in payload.model_fields_set and agent is not None and agent.surface:
        payload.kind = SessionKind(agent.surface)
    # server-side refusal, not just hidden menu
    if payload.kind.value not in await settings_store.enabled_kinds():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="이 기능은 사용할 수 없습니다."
        )
    await _validate_session_links(
        db,
        user,
        payload.kind,
        project_id=payload.project_id,
        agent_id=payload.agent_id,
    )
    if agent is not None and agent.retired:
        # retired agents keep old conversations, no new ones
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="agent_retired")
    if agent is not None and user.role is not UserRole.admin and (
            agent.catalog_key or "") in starter.draft_agents():
        # in evaluation: admins only
        raise HTTPException(status_code=404, detail="agent_not_found")
    if payload.model == "auto":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="auto_is_not_a_model_id",
        )
    model = payload.model or ""
    if not model and not (agent is not None and agent.model):
        model = _personal_pick(user, payload.kind)
    session = ChatSession(
        **({"id": payload.id} if payload.id else {}),
        user_id=user.id,
        kind=payload.kind,
        project_id=payload.project_id,
        agent_id=payload.agent_id,
        model=model,
        local_only=payload.local_only,
        reasoning_mode=_stored_reasoning(payload.reasoning_mode),
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return SessionOut.of(session, [])


@router.patch("/{session_id}", response_model=SessionOut)
async def patch_session(session_id: str, payload: SessionPatch, user: CurrentUser, db: DbSession):
    session = await _owned(db, user, session_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("model") == "auto":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="auto_is_not_a_model_id",
        )
    if changes.get("local_only") is None:
        changes.pop("local_only", None)
    elif session.local_only and not changes["local_only"] and await _has_turns(db, session):
        # a local-only conversation's earlier turns were never masked: they stay inside
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="local_only_locked")
    if "render_template_id" in changes:
        if not await user_templates.usable(db, user.id, changes["render_template_id"]):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="design_template_not_found")
        changes["render_template_id"] = _resolved_template_id(
            changes["render_template_id"], session.kind, keep=session.render_template_id
        )
    if "project_id" in changes:
        await _validate_session_links(
            db,
            user,
            session.kind,
            project_id=changes["project_id"],
            agent_id=session.agent_id,
        )
    moved_project = "project_id" in changes and changes["project_id"] != session.project_id
    if changes.get("title") is not None:
        # set title sticks; clearing returns naming to the document
        changes["title"] = " ".join(changes["title"].split())[:200]
        changes["title_set_by_user"] = bool(changes["title"])
    else:
        changes.pop("title", None)
    if "reasoning_mode" in changes:
        changes["reasoning_mode"] = _stored_reasoning(changes["reasoning_mode"])
    for field, value in changes.items():
        setattr(session, field, value)
    if set(changes) != {"reasoning_mode"}:
        # the reasoning choice alone does not move the conversation up the list
        session.updated_at = utcnow()
    db.add(session)
    await db.commit()
    await db.refresh(session)
    if moved_project:
        # uploads move to the new project's collection
        await reindex_session_files(db, user.id, session)
    return SessionOut.of(session)


async def _has_turns(db: AsyncSession, session: ChatSession) -> bool:
    found = (await db.exec(select(Message.id).where(Message.session_id == session.id)
                           .limit(1))).first()
    return found is not None


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: str,
    user: CurrentUser,
    db: DbSession,
    request: Request = None,  # type: ignore[assignment]
    files: bool = False,
):
    """`files`: the files attached or made in it go too; else they stay in the file box."""
    session = await _owned(db, user, session_id)
    counts = await _conversation_counts(db, [session.id])
    await db.exec(delete(Message).where(Message.session_id == session.id))
    kept: set[str] = set()
    counts["artifacts"] = await _delete_artifacts_of(db, [session.id], kept)
    gone = await delete_session_files(db, [session.id]) if files else 0
    await forget_session_files(db, [session.id])
    if session.index_key:
        await index_cleanup.forget_collection(db, collection=session.index_key)
    await db.delete(session)
    db.add(audit_service.deletion(
        user, request, action="conversation.delete", ids=[session.id], counts=counts,
        note=_files_note(counts["files"], gone),
    ))
    await db.commit()
    office_doc.drop_files(kept)
    await _stop_deleted([session_id])


async def _stop_deleted(session_ids: list[str]) -> None:
    """Stops what still answers a deleted conversation, here or on another replica."""
    for session_id in session_ids:
        fire_stop_locally(session_id)
        await stop_signal.broadcast(session_id)


#: conversation uploads stay in the file box; only their search entries go
_FILES_KEPT = "첨부 파일은 삭제하지 않음"


def _files_note(files: int, gone: int) -> str:
    """The audit note on a conversation's files: kept in the file box, or deleted with it."""
    if not files:
        return ""
    return f"파일 {gone}개 함께 삭제" if gone else _FILES_KEPT


async def _conversation_counts(db: DbSession, session_ids: list[str]) -> dict[str, int]:
    """What deleting these conversations takes (messages) or touches (uploads)."""
    messages = (
        await db.exec(
            select(func.count()).select_from(Message)
            .where(col(Message.session_id).in_(session_ids))
        )
    ).one()
    files = (
        await db.exec(
            select(func.count()).select_from(StoredFile)
            .where(col(StoredFile.session_id).in_(session_ids))
        )
    ).one()
    return {"sessions": len(session_ids), "messages": int(messages), "files": int(files)}


async def _delete_artifacts_of(
    db: DbSession, session_ids: list[str], files: set[str] | None = None
) -> int:
    """Deletes these conversations' artifacts (versions first); returns the count. `files`
    collects the office documents' version files, for the caller to drop after its commit."""
    made = (
        await db.exec(select(Artifact.id).where(col(Artifact.session_id).in_(session_ids)))
    ).all()
    if made and files is not None:
        office = (await db.exec(select(Artifact).where(
            col(Artifact.id).in_(made), col(Artifact.kind).in_(office_doc.FILE_KINDS)))).all()
        files |= await office_doc.kept_files(db, list(office))
    if made:
        await db.exec(delete(ArtifactVersion).where(col(ArtifactVersion.artifact_id).in_(made)))
        await db.exec(delete(Artifact).where(col(Artifact.id).in_(made)))
    return len(made)


@router.post("/delete")
async def delete_sessions(
    payload: SessionBulkDelete,
    user: CurrentUser,
    db: DbSession,
    request: Request = None,  # type: ignore[assignment]
):
    """Deletes many conversations; `all` separate from an id list. One audit event."""
    query = select(ChatSession).where(owned_by(user.id))
    if not payload.all:
        if not payload.ids:
            return {"deleted": 0}
        query = query.where(col(ChatSession.id).in_(payload.ids))
    rows = (await db.exec(query)).all()
    if not rows:
        return {"deleted": 0}

    ids = [row.id for row in rows]
    counts = await _conversation_counts(db, ids)
    await db.exec(delete(Message).where(col(Message.session_id).in_(ids)))

    kept: set[str] = set()
    artifacts_deleted = await _delete_artifacts_of(db, ids, kept)
    counts["artifacts"] = artifacts_deleted
    gone = await delete_session_files(db, ids) if payload.files else 0
    await forget_session_files(db, ids)
    await index_cleanup.forget_collections(db, [row.index_key for row in rows if row.index_key])

    await db.exec(delete(ChatSession).where(col(ChatSession.id).in_(ids)))
    db.add(audit_service.deletion(
        user, request, action="conversation.bulk_delete", ids=ids, counts=counts,
        everything=payload.all, note=_files_note(counts["files"], gone),
    ))
    await db.commit()
    office_doc.drop_files(kept)
    await _stop_deleted(ids)
    return {"deleted": len(ids), "artifactsDeleted": artifacts_deleted, "filesDeleted": gone}


@router.get("/{session_id}/messages", response_model=list[MessageOut])
async def list_messages(session_id: str, user: CurrentUser, db: DbSession):
    await _owned(db, user, session_id)
    links = await message_links.run_links(db, session_id)
    return [message_links.linked(m, links) for m in await _history(db, session_id)]


def _earlier_answer(row: Message) -> dict[str, Any]:
    """Answer fields carried by its replacement row: words, steps, artifacts, route."""
    return {
        "id": row.id,
        "content": row.content,
        "model": row.model,
        "usage": row.usage,
        "steps": row.steps,
        "artifactIds": row.artifact_ids,
        "routing": row.routing,
        "rating": row.rating.value if row.rating else None,
        "createdAt": row.created_at.isoformat() if row.created_at else None,
    }
