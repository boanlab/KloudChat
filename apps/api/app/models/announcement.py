"""Announcements an administrator posts, and who has seen them."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Column, Date, DateTime, Text, text
from sqlmodel import Field, SQLModel

from app.models.user import utcnow


def _flag() -> Column:
    return Column(Boolean, nullable=False, server_default=text("false"))


class Announcement(SQLModel, table=True):
    __tablename__ = "announcements"

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    title_ko: str = Field(max_length=120)
    #: empty: the English screen shows the Korean
    title_en: str = Field(default="", max_length=200)
    body_ko: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    body_en: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    #: a bar on every screen until closed or over
    important: bool = Field(default=False, sa_column=_flag())
    #: also above the sign-in form, for anyone
    on_login: bool = Field(default=False, sa_column=_flag())
    starts_on: date = Field(sa_column=Column(Date, nullable=False))
    #: last day of the bar and the sign-in notice; the list keeps the row
    ends_on: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    #: `legal:terms:2` when a scheduled document posted it; goes when that version does
    source: str | None = Field(default=None, index=True)
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    created_by: str | None = Field(default=None)


class AnnouncementRead(SQLModel, table=True):
    __tablename__ = "announcement_reads"

    announcement_id: str = Field(
        foreign_key="announcements.id", primary_key=True, ondelete="CASCADE"
    )
    user_id: str = Field(
        foreign_key="users.id", primary_key=True, index=True, ondelete="CASCADE"
    )


__all__ = ["Announcement", "AnnouncementRead"]
