"""The audit trail's seals, and what administrators are warned about."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.user import utcnow


def _at(nullable: bool = False) -> Column:
    return Column(DateTime(timezone=True), nullable=nullable)


class AuditSeal(SQLModel, table=True):
    """One audit event's place in the chain: keyed digest of its content and the seal before."""

    __tablename__ = "audit_seals"

    seq: int = Field(sa_column=Column(BigInteger, primary_key=True, autoincrement=False))
    event_id: str = Field(unique=True, index=True)
    mac: str


class AuditChain(SQLModel, table=True):
    """Both ends of the chain, themselves signed; single row `id = 1`."""

    __tablename__ = "audit_chain"

    id: int = Field(default=1, primary_key=True)
    #: which key signed it
    key_id: str
    #: last seal removed by retention
    start_seq: int = Field(default=0, sa_column=Column(BigInteger, nullable=False))
    start_mac: str = Field(default="")
    head_seq: int = Field(default=0, sa_column=Column(BigInteger, nullable=False))
    head_mac: str = Field(default="")
    signature: str = Field(default="")
    #: last pass that left nothing unsealed
    swept_at: datetime | None = Field(default=None, sa_column=_at(True))
    checked_at: datetime | None = Field(default=None, sa_column=_at(True))
    result: dict | None = Field(default=None, sa_column=Column(JSONB, nullable=True))


class SecurityAlert(SQLModel, table=True):
    """One suspicious thing; repeats are counted on the open row."""

    __tablename__ = "security_alerts"

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    kind: str = Field(index=True)
    #: an account's email, an address, an output's name
    subject: str = Field(default="")
    detail: dict | None = Field(default=None, sa_column=Column(JSONB, nullable=True))
    count: int = Field(default=1)
    first_at: datetime = Field(default_factory=utcnow, sa_column=_at())
    last_at: datetime = Field(default_factory=utcnow, sa_column=_at())
    mailed_at: datetime | None = Field(default=None, sa_column=_at(True))
    acknowledged_at: datetime | None = Field(default=None, sa_column=_at(True))
    acknowledged_by: str | None = Field(default=None)


__all__ = ["AuditChain", "AuditSeal", "SecurityAlert"]
