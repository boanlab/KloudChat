"""Instance-wide policy; single row `id = 'default'`."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.core.config import settings
from app.models.user import utcnow


class Governance(SQLModel, table=True):
    __tablename__ = "governance"

    id: str = Field(default="default", primary_key=True)
    #: PII redaction (RRN, phone, card, email) before any model
    pii_masking: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false"))
    )
    #: full-envelope check before external/hybrid models
    external_data_guard: bool = Field(
        default=True, sa_column=Column(Boolean, nullable=False, server_default=text("true"))
    )
    #: upper bound: raw external delivery only if admin permits
    allow_user_raw_external: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false"))
    )
    #: strict-local ids, revalidated against live catalogue
    privacy_safe_model_ids: list = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    #: internal material forces strict-local: the `local/` model itself, else the first
    #: privacy-safe model
    internal_data_strict_local: bool = Field(
        default_factory=lambda: settings.internal_data_strict_local_default,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )
    #: web search in a strict-local turn: `ask` each time (default), `allow` (queries only, no
    #: card) or `off`; a project may only make it stricter (`search_consent`)
    strict_local_web_search: str = Field(
        default="ask", sa_column=Column(String, nullable=False, server_default="ask")
    )
    intent_filter: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false"))
    )
    blocked_categories: list = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    #: minutes; 0 disables. Browser-enforced (only it knows idleness).
    idle_timeout_minutes: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    retention_days: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    #: audit log, whole years; 0 keeps everything
    audit_retention_years: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    updated_by: str | None = Field(default=None)


__all__ = ["Governance"]
