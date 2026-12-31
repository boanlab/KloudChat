"""Terms, privacy policy and notices, one row per published version."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Column, Date, DateTime, Text, text
from sqlmodel import Field, SQLModel

from app.models.user import utcnow

#: `LegalDocument.version` of the unpublished working copy
DRAFT = 0


class LegalDocument(SQLModel, table=True):
    __tablename__ = "legal_documents"

    kind: str = Field(primary_key=True, max_length=20)
    version: int = Field(primary_key=True)
    body_ko: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    #: empty: the English screen shows the Korean text
    body_en: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    effective_on: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    #: accounts that agreed to an earlier version agree again; off for a wording fix
    ask_again: bool = Field(
        default=True, sa_column=Column(Boolean, nullable=False, server_default=text("true"))
    )
    #: publication time, or the draft's last save
    saved_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    saved_by: str | None = Field(default=None)
    #: kept for the record, no longer shown to anyone but administrators
    withdrawn_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )


__all__ = ["DRAFT", "LegalDocument"]
