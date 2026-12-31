"""Attached files of a turn."""

from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, exists, or_
from sqlmodel import col, select

from app.core.deps import DbSession
from app.models.chat import ChatSession, Message, owned_by
from app.models.user import User, utcnow
from app.models.workspace import StoredFile


async def _owned_attachments(
    db: DbSession, user: User, attachment_ids: list[str] | None
) -> tuple[list[StoredFile], list[dict] | None]:
    """Resolves every requested upload; foreign ids are refused, not dropped."""
    if not attachment_ids:
        return [], None
    ids = list(dict.fromkeys(attachment_ids))
    found = (
        await db.exec(
            select(StoredFile).where(
                col(StoredFile.id).in_(ids),
                StoredFile.user_id == user.id,
            )
        )
    ).all()
    by_id = {row.id: row for row in found}
    if len(by_id) != len(ids):
        # same response for missing and foreign id
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="attachment_not_found",
        )
    rows = [by_id[file_id] for file_id in ids]
    metadata = [
        {
            "id": row.id,
            "name": row.name,
            "size": row.size,
            "type": row.mime,
            "error": row.error,
        }
        for row in rows
    ]
    return rows, metadata


def _worth_listing(rows: list[ChatSession], empty: set[str]) -> list[ChatSession]:
    """Lists non-empty sessions and recent in-flight ones."""
    fresh = utcnow() - timedelta(minutes=1)
    return [
        row
        for row in rows
        if row.id not in empty or row.artifact_id or row.pinned or row.created_at > fresh
    ]


def _listed(user_id: str):
    """`_worth_listing` in SQL: own, and with messages, an artifact, a pin or just made."""
    fresh = utcnow() - timedelta(minutes=1)
    return and_(
        owned_by(user_id),
        or_(
            exists().where(col(Message.session_id) == col(ChatSession.id)),
            col(ChatSession.artifact_id).is_not(None),
            col(ChatSession.pinned).is_(True),
            col(ChatSession.created_at) > fresh,
        ),
    )
