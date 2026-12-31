"""Announcements: members read them, administrators post them."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import Field
from sqlmodel import col, func, select

from app.core.deps import AdminUser, CurrentUser, DbSession, client_ip
from app.models.announcement import Announcement
from app.models.user import AuditEvent, User
from app.schemas.auth import Wire
from app.services import announcements
from app.services.legal import today

router = APIRouter(tags=["announcements"])


class AnnouncementIn(Wire):
    title_ko: str = Field(max_length=120)
    title_en: str = Field(default="", max_length=200)
    body_ko: str = Field(default="", max_length=20_000)
    body_en: str = Field(default="", max_length=20_000)
    important: bool = False
    on_login: bool = False
    #: empty: today
    starts_on: date | None = None
    ends_on: date | None = None


class ReadIn(Wire):
    ids: list[str] = Field(max_length=announcements.LISTED)


@router.get("/announcements")
async def list_announcements(user: CurrentUser, db: DbSession):
    return await announcements.for_user(db, user)


@router.post("/announcements/read", status_code=status.HTTP_204_NO_CONTENT)
async def read_announcements(payload: ReadIn, user: CurrentUser, db: DbSession):
    """Seen in the list, or its bar closed."""
    await announcements.mark_read(db, user.id, payload.ids)


def _row(row: Announcement) -> dict:
    on = today()
    state = "scheduled" if row.starts_on > on else "showing" if announcements.showing(row, on) \
        else "over"
    return {
        **announcements.texts(row), "important": row.important, "onLogin": row.on_login,
        "startsOn": row.starts_on, "endsOn": row.ends_on, "state": state,
    }


def _fill(row: Announcement, payload: AnnouncementIn) -> Announcement:
    if not payload.title_ko.strip():
        raise HTTPException(422, detail="제목을 입력하세요.")
    starts_on = payload.starts_on or today()
    if payload.ends_on and payload.ends_on < starts_on:
        raise HTTPException(422, detail="종료일은 시작일보다 빠를 수 없습니다.")
    row.title_ko, row.title_en = payload.title_ko.strip(), payload.title_en.strip()
    row.body_ko, row.body_en = payload.body_ko.strip(), payload.body_en.strip()
    row.important, row.on_login = payload.important, payload.on_login
    row.starts_on, row.ends_on = starts_on, payload.ends_on
    return row


def _audit(db, request: Request, admin: User, action: str, title: str) -> None:
    db.add(AuditEvent(
        actor_id=admin.id, action=action, target=title, ip=client_ip(request),
        user_agent=request.headers.get("User-Agent", "")[:400],
    ))


async def _load(db, announcement_id: str) -> Announcement:
    row = await db.get(Announcement, announcement_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not_found")
    return row


@router.get("/admin/announcements")
async def list_all(
    admin: AdminUser, db: DbSession,
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
):
    total = (await db.exec(select(func.count()).select_from(Announcement))).one()
    rows = (await db.exec(
        select(Announcement)
        .order_by(col(Announcement.starts_on).desc(), col(Announcement.created_at).desc())
        .offset(offset).limit(limit)
    )).all()
    return {"items": [_row(row) for row in rows], "total": total}


@router.post("/admin/announcements", status_code=status.HTTP_201_CREATED)
async def create(payload: AnnouncementIn, request: Request, admin: AdminUser, db: DbSession):
    row = _fill(Announcement(title_ko="", starts_on=today(), created_by=admin.id), payload)
    db.add(row)
    _audit(db, request, admin, "announcement.create", row.title_ko)
    await db.commit()
    await db.refresh(row)
    return _row(row)


@router.put("/admin/announcements/{announcement_id}")
async def update(
    announcement_id: str, payload: AnnouncementIn, request: Request, admin: AdminUser,
    db: DbSession,
):
    """Whoever has seen it is not told again."""
    row = _fill(await _load(db, announcement_id), payload)
    db.add(row)
    _audit(db, request, admin, "announcement.update", row.title_ko)
    await db.commit()
    await db.refresh(row)
    return _row(row)


@router.delete("/admin/announcements/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(announcement_id: str, request: Request, admin: AdminUser, db: DbSession):
    row = await _load(db, announcement_id)
    _audit(db, request, admin, "announcement.delete", row.title_ko)
    await announcements.drop(db, [row.id])
    await db.commit()
