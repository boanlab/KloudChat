"""Security alerts and the audit trail's tamper check, for administrators."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import Field
from sqlmodel import col, select

from app.core.deps import AdminUser, DbSession, client_ip
from app.models.security import AuditChain, SecurityAlert
from app.models.user import AuditEvent, utcnow
from app.schemas.auth import Wire
from app.services import security_alerts

router = APIRouter(prefix="/admin/security", tags=["security"])


class AcknowledgeIn(Wire):
    ids: list[str] = Field(min_length=1, max_length=200)


async def _out(db: DbSession) -> dict:
    rows = (await db.exec(
        select(SecurityAlert).where(col(SecurityAlert.acknowledged_at).is_(None))
        .order_by(col(SecurityAlert.last_at).desc()).limit(200)
    )).all()
    chain = await db.get(AuditChain, 1, populate_existing=True)
    return {
        "alerts": [
            {"id": r.id, "kind": r.kind, "subject": r.subject, "detail": r.detail or {},
             "count": r.count, "firstAt": r.first_at, "lastAt": r.last_at}
            for r in rows
        ],
        "check": {"at": chain.checked_at, **(chain.result or {})}
        if chain is not None and chain.checked_at is not None else None,
    }


@router.get("")
async def security_state(admin: AdminUser, db: DbSession):
    """Open alerts, latest first, and the last tamper check."""
    return await _out(db)


@router.post("/acknowledge")
async def acknowledge(payload: AcknowledgeIn, request: Request, admin: AdminUser, db: DbSession):
    rows = (await db.exec(select(SecurityAlert).where(
        col(SecurityAlert.id).in_(payload.ids),
        col(SecurityAlert.acknowledged_at).is_(None)))).all()
    for row in rows:
        row.acknowledged_at, row.acknowledged_by = utcnow(), admin.id
        db.add(row)
        db.add(AuditEvent(
            actor_id=admin.id, action="alert.acknowledge", target=row.subject, detail=row.kind,
            ip=client_ip(request), user_agent=request.headers.get("User-Agent", "")[:400]))
    await db.commit()
    return await _out(db)


@router.post("/check")
async def check_trail(admin: AdminUser, db: DbSession):
    """Check the audit trail now."""
    await security_alerts.verify(db)
    return await _out(db)
