"""Shared by the session routes: the router, the owner check and small helpers."""

from __future__ import annotations

import logging
import re

from fastapi import APIRouter, HTTPException, status
from sqlmodel import col, select

from app.core.deps import DbSession
from app.models.chat import ChatSession, Message
from app.models.user import User
from app.models.workspace import Artifact, ArtifactKind
from app.services import deck as deck_service
from app.services.workspace_context import WorkspaceContextError

log = logging.getLogger("app.routers.sessions")
router = APIRouter(prefix="/sessions", tags=["sessions"])


async def _owned(db: DbSession, user: User, session_id: str) -> ChatSession:
    session = await db.get(ChatSession, session_id)
    # same answer for missing/foreign
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="session_not_found")
    return session


async def _history(db: DbSession, session_id: str) -> list[Message]:
    result = await db.exec(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(col(Message.created_at), col(Message.id))
    )
    return list(result.all())


def _raise_workspace_error(exc: WorkspaceContextError) -> None:
    code = str(exc)
    missing = code in {
        "agent_not_found",
        "project_not_found",
        "attachment_not_found",
    }
    raise HTTPException(
        status_code=(
            status.HTTP_404_NOT_FOUND
            if missing
            # literal 422: Starlette constant name varies by version
            else 422
        ),
        detail=code,
    ) from exc


def _part_texts(artifact: Artifact) -> list[str]:
    """Each part's own words in order — what a restructure must not lose."""
    data = artifact.data or {}
    if artifact.kind is ArtifactKind.deck:
        out = []
        for slide in data.get("slides") or []:
            pieces = [deck_service.notes._drafted_text(slide)]
            for row in slide.get("rows") or []:
                if isinstance(row, list):
                    pieces.append(" | ".join(str(c) for c in row))
            for metric in slide.get("metrics") or []:
                if isinstance(metric, dict):
                    pieces.append(" ".join(str(v) for v in metric.values()))
            out.append("\n".join(piece for piece in pieces if piece))
        return out
    return [
        re.sub(r"<[^>]+>", " ", str(p.get("content") or "")) for p in data.get("sections") or []
    ]
