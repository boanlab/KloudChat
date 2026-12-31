"""Announcements: what is up now, for whom it is new, and the notice of a coming document."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.announcement import Announcement, AnnouncementRead
from app.models.user import User
from app.services.legal import LABEL, local_date, today

#: rows the user's list shows
LISTED = 100


def showing(row: Announcement, on: date) -> bool:
    return row.starts_on <= on and (row.ends_on is None or on <= row.ends_on)


async def _posted(db: AsyncSession, on: date) -> list[Announcement]:
    return list((await db.exec(
        select(Announcement).where(col(Announcement.starts_on) <= on)
        .order_by(col(Announcement.starts_on).desc(), col(Announcement.created_at).desc())
        .limit(LISTED)
    )).all())


async def for_user(db: AsyncSession, user: User) -> list[dict]:
    """Newest first. `unread` leaves out what was posted before the account was made."""
    on = today()
    rows = await _posted(db, on)
    seen = set((await db.exec(select(AnnouncementRead.announcement_id).where(
        col(AnnouncementRead.user_id) == user.id))).all())
    out = []
    for row in rows:
        unseen = row.id not in seen
        bar = unseen and row.important and showing(row, on)
        out.append({
            **texts(row),
            "important": row.important,
            "startsOn": row.starts_on,
            "unread": bar or (unseen and (row.created_at >= user.created_at
                                          or row.starts_on > local_date(user.created_at))),
            "bar": bar,
        })
    return out


def texts(row: Announcement) -> dict:
    return {
        "id": row.id, "titleKo": row.title_ko, "titleEn": row.title_en,
        "bodyKo": row.body_ko, "bodyEn": row.body_en,
    }


async def mark_read(db: AsyncSession, user_id: str, ids: list[str]) -> None:
    for attempt in range(2):
        known = set((await db.exec(
            select(Announcement.id).where(col(Announcement.id).in_(ids)))).all())
        seen = set((await db.exec(select(AnnouncementRead.announcement_id).where(
            col(AnnouncementRead.user_id) == user_id,
            col(AnnouncementRead.announcement_id).in_(ids)))).all())
        for found in known - seen:
            db.add(AnnouncementRead(announcement_id=found, user_id=user_id))
        try:
            await db.commit()
            return
        except IntegrityError:
            # another tab marked it first, or it was just deleted: look again
            await db.rollback()
            if attempt:
                raise


async def on_login(db: AsyncSession) -> list[dict]:
    """For the sign-in screen; no account needed."""
    on = today()
    return [texts(row) for row in await _posted(db, on) if row.on_login and showing(row, on)]


def of_document(kind: str, version: int, effective_on: date, *, revised: bool, asks: bool,
                admin_id: str) -> Announcement:
    """The bar that tells of a document until the day before it takes effect."""
    ko, en = LABEL[kind]
    link = f"/legal/{kind}?version={version}"
    day_ko = f"{effective_on.year}년 {effective_on.month}월 {effective_on.day}일"
    day_en = f"{effective_on:%B} {effective_on.day}, {effective_on.year}"
    body_ko = f"{day_ko}부터 {'변경된 ' if revised else ''}문서가 적용됩니다: [{ko} 보기]({link})"
    body_en = (f"The {'updated ' if revised else ''}document takes effect on {day_en}: "
               f"[{en}]({link})")
    if asks:
        body_ko += "\n\n시행일 이후 로그인하거나 화면을 새로 열 때 동의를 요청합니다."
        body_en += ("\n\nAfter that date, you'll be asked to agree when you sign in or reopen the "
                    "app.")
    return Announcement(
        title_ko=f"{ko} {'개정' if revised else '시행'} 안내 ({day_ko} 시행)",
        title_en=f"{en}: {'changes take' if revised else 'takes'} effect on {day_en}",
        body_ko=body_ko, body_en=body_en, important=True, starts_on=today(),
        ends_on=effective_on - timedelta(days=1), source=f"legal:{kind}:{version}",
        created_by=admin_id,
    )


async def drop_document(db: AsyncSession, kind: str, version: int) -> None:
    """Caller commits."""
    ids = (await db.exec(select(Announcement.id).where(
        Announcement.source == f"legal:{kind}:{version}"))).all()
    await drop(db, list(ids))


async def drop(db: AsyncSession, ids: list[str]) -> None:
    """Caller commits."""
    await db.exec(delete(AnnouncementRead).where(col(AnnouncementRead.announcement_id).in_(ids)))
    await db.exec(delete(Announcement).where(col(Announcement.id).in_(ids)))


__all__ = ["drop", "drop_document", "for_user", "mark_read", "of_document", "on_login", "showing",
           "texts"]
