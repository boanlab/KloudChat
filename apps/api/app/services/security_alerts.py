"""Warnings for administrators: signs of a break-in in the audit trail, a tampered trail, and
log outputs that stopped. Shown on the audit page, and mailed when mail is set up."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import log_output
from app.core.config import settings
from app.core.db import SessionLocal
from app.models.security import AuditChain, SecurityAlert
from app.models.user import AuditEvent, User, UserRole, UserStatus, utcnow
from app.services import audit_chain, mail, settings_store

log = logging.getLogger(__name__)

INTERVAL_SEC = 30.0
VERIFY_EVERY = timedelta(days=1)
#: an open alert within this is counted up, not raised again
_SAME = timedelta(days=1)
#: older events are history (the first pass over an existing trail)
_NEWS = timedelta(hours=1)
#: different accounts failing from one address: a shared campus address sees a few
_SPRAY_ACCOUNTS = 20
_SPRAY_WINDOW = timedelta(minutes=10)
_OUTPUT_SILENT_SEC = 300
_MAIL_RETRY_SEC = 600
_mail_after = 0.0

#: kind → what the mail calls it; the screen has its own words
KINDS: dict[str, str] = {
    "login_locked": "로그인 연속 실패로 계정 잠김",
    "login_spray": "한 IP 주소에서 여러 계정의 로그인 실패",
    "token_reuse": "이미 사용한 로그인 토큰의 재사용(탈취 의심)",
    "admin_granted": "관리자 권한 부여",
    "audit_tampered": "감사 로그 위·변조 의심",
    "audit_restarted": "감사 로그 보호를 새로 시작함(업데이트나 서명 키 변경 직후에는 정상)",
    "log_output": "로그 저장 또는 전송 실패",
}


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


async def _raise(db: AsyncSession, kind: str, subject: str = "", **detail: Any) -> None:
    now = utcnow()
    row = (await db.exec(
        select(SecurityAlert).where(
            SecurityAlert.kind == kind, SecurityAlert.subject == subject,
            col(SecurityAlert.acknowledged_at).is_(None),
            col(SecurityAlert.last_at) > now - _SAME)
        .order_by(col(SecurityAlert.last_at).desc()).limit(1)
    )).first()
    if row is None:
        row = SecurityAlert(kind=kind, subject=subject, first_at=now)
    else:
        row.count += 1
    row.last_at = now
    row.detail = detail or None
    db.add(row)
    # found again by the next one of this batch
    await db.flush()


async def _failures(db: AsyncSession, since: datetime, *conditions: Any, what: Any) -> int:
    return int((await db.exec(select(what).select_from(AuditEvent).where(
        AuditEvent.action == "login", AuditEvent.detail == "failed",
        col(AuditEvent.at) > since, *conditions))).one())


async def judge(db: AsyncSession, rows: list[AuditEvent]) -> None:
    """Raise what the new events show."""
    now = utcnow()
    rows = [row for row in rows if _utc(row.at) > now - _NEWS]
    signins = [row for row in rows if row.action == "login"]
    refused = [row for row in signins if row.detail in ("failed", "locked")]
    for email in dict.fromkeys(row.target for row in refused if row.target):
        mine = [row for row in refused if row.target == email]
        window = now - timedelta(minutes=settings.login_lockout_min)
        if any(row.detail == "locked" for row in mine) or await _failures(
            db, window, AuditEvent.target == email, what=func.count(),
        ) >= max(1, settings.login_max_failures):
            await _raise(db, "login_locked", email, ip=mine[-1].ip)
    for ip in dict.fromkeys(row.ip for row in refused if row.ip):
        accounts = await _failures(db, now - _SPRAY_WINDOW, AuditEvent.ip == ip,
                                   what=func.count(func.distinct(AuditEvent.target)))
        if accounts >= _SPRAY_ACCOUNTS:
            await _raise(db, "login_spray", ip, accounts=accounts)
    for row in signins:
        if row.detail == "refresh_reuse":
            user = await db.get(User, row.actor_id) if row.actor_id else None
            await _raise(db, "token_reuse", user.email if user else "", ip=row.ip)
    for row in rows:
        if row.action == "user.role" and row.detail == "role=admin":
            admin = await db.get(User, row.actor_id) if row.actor_id else None
            await _raise(db, "admin_granted", row.target, by=admin.email if admin else "",
                         ip=row.ip)


async def verify(db: AsyncSession) -> dict[str, Any]:
    """Check the chain now; a finding not reported before raises an alert. Commits."""
    await audit_chain.lock(db)
    chain = await db.get(AuditChain, 1)
    before = dict(chain.result or {}) if chain else {}
    result = await audit_chain.verify(db)
    if not result["ok"]:
        log.error("audit trail check failed: %d changed, %d missing, %d unsealed, ends ok: %s",
                  result["changed"], result["missing"], result["unsealed"], result["ends"])
    if not result["ok"] and result | {"checked": 0} != before | {"checked": 0}:
        await _raise(db, "audit_tampered",
                     **{k: result[k] for k in ("changed", "missing", "unsealed", "ends")})
    await db.commit()
    return result


async def run_once() -> None:
    """One pass: seal, judge, check the trail once a day, mail."""
    async with SessionLocal() as db:
        await audit_chain.lock(db)
        _, restarted = await audit_chain.seal_new(db, lambda rows: judge(db, rows))
        if restarted:
            await _raise(db, "audit_restarted")
        for output in log_output.failing(_OUTPUT_SILENT_SEC):
            await _raise(db, "log_output", output)
        chain = await db.get(AuditChain, 1)
        due = chain is None or chain.checked_at is None or (
            _utc(chain.checked_at) < utcnow() - VERIFY_EVERY)
        await db.commit()
    if due:
        async with SessionLocal() as db:
            await verify(db)
    async with SessionLocal() as db:
        await _mail(db)


def _line(row: SecurityAlert) -> str:
    at = _utc(row.first_at).astimezone(ZoneInfo(settings.timezone)).strftime("%Y-%m-%d %H:%M")
    ip = (row.detail or {}).get("ip")
    return " · ".join(filter(None, (
        at, KINDS.get(row.kind, row.kind), row.subject, f"IP {ip}" if ip else "")))


async def _mail(db: AsyncSession) -> None:
    """New alerts to every administrator, in one message."""
    global _mail_after
    if time.monotonic() < _mail_after:
        return
    # lock: two replicas never send the same alert
    await audit_chain.lock(db)
    rows = (await db.exec(
        select(SecurityAlert).where(
            col(SecurityAlert.mailed_at).is_(None), col(SecurityAlert.acknowledged_at).is_(None),
            col(SecurityAlert.first_at) > utcnow() - _NEWS)
        .order_by(col(SecurityAlert.first_at)).limit(50)
    )).all()
    if not rows or not await settings_store.mail_enabled():
        return
    admins = (await db.exec(select(User.email).where(
        col(User.role) == UserRole.admin, col(User.status) == UserStatus.active))).all()
    base = (await settings_store.smtp_config())["baseUrl"].rstrip("/")
    subject, body = mail.alert_message(lines=[_line(row) for row in rows],
                                       link=f"{base}/admin/governance")
    reached = 0
    for email in admins:
        try:
            await mail.send(to=email, subject=subject, body=body)
            reached += 1
        except mail.MailError:
            # logged there
            continue
    if not reached:
        _mail_after = time.monotonic() + _MAIL_RETRY_SEC
        return
    for row in rows:
        row.mailed_at = utcnow()
        db.add(row)
    await db.commit()


async def watch(interval: float = INTERVAL_SEC) -> None:
    """Boot-time loop."""
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the next pass picks up what this one left
            log.warning("security watch failed: %s", exc)
        await asyncio.sleep(interval)


async def unread(db: AsyncSession) -> int:
    """Alerts nobody has acknowledged."""
    return int((await db.exec(select(func.count()).select_from(SecurityAlert).where(
        col(SecurityAlert.acknowledged_at).is_(None)))).one())


__all__ = ["KINDS", "judge", "run_once", "unread", "verify", "watch"]
