"""Tamper evidence for the audit trail: every event is sealed into a keyed hash chain, and a
copy of it goes to the log outputs as it is committed.

The key comes from the environment, so somebody who can only write to the database can neither
change, remove nor slip in a sealed event unnoticed. Rolling the whole database back to an
earlier state is visible only against the log copies."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, event, func, not_, or_, text
from sqlalchemy.orm import Session
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.models.security import AuditChain, AuditSeal
from app.models.user import AuditEvent, utcnow

log = logging.getLogger(__name__)
trail = logging.getLogger("kchat.audit")

#: pg_advisory_xact_lock key
_LOCK_KEY = 7361
_BATCH = 2000
#: `privacy.*` events gain the turn's routing when its answer ends
_OPEN_FOR = timedelta(hours=6)
#: longer than `_OPEN_FOR`: what each pass looks back over
_LOOK_BACK = timedelta(days=1)
_LISTED = 20


def _utc(at: datetime) -> datetime:
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(UTC)


# ── log copies ─────────────────────────────────────────────────────────────


def _copy(row: AuditEvent) -> str:
    return json.dumps({
        "id": row.id, "at": _utc(row.at).isoformat(), "actor": row.actor_id, "action": row.action,
        "target": row.target, "detail": row.detail, "metadata": row.event_metadata,
        "ip": row.ip, "severity": row.severity,
    }, ensure_ascii=False, default=str)


@event.listens_for(Session, "after_flush")
def _collect(session: Session, _context: Any) -> None:
    lines = [_copy(row) for row in session.new if isinstance(row, AuditEvent)]
    if lines:
        session.info.setdefault("audit_lines", []).extend(lines)


@event.listens_for(Session, "after_commit")
def _write(session: Session) -> None:
    for line in session.info.pop("audit_lines", ()):
        trail.info("%s", line)


@event.listens_for(Session, "after_rollback")
def _forget(session: Session) -> None:
    session.info.pop("audit_lines", None)


# ── seals ──────────────────────────────────────────────────────────────────


def _key() -> bytes:
    return hashlib.sha256(f"kchat-audit|{settings.secret_key or settings.jwt_secret}".encode()
                          ).digest()


def _mac(key: bytes, *parts: object) -> str:
    return hmac.new(key, "|".join(map(str, parts)).encode(), hashlib.sha256).hexdigest()


def _key_id(key: bytes) -> str:
    return _mac(key, "id")[:16]


def _content(row: AuditEvent) -> str:
    return json.dumps([
        row.id, _utc(row.at).isoformat(), row.actor_id, row.action, row.target, row.detail,
        row.event_metadata, row.ip, row.user_agent, row.severity,
    ], ensure_ascii=False, sort_keys=True, default=str)


def _seal(key: bytes, before: str, seq: int, row: AuditEvent) -> str:
    return _mac(key, before, seq, _content(row))


def _sign(key: bytes, chain: AuditChain) -> str:
    return _mac(key, "chain", chain.start_seq, chain.start_mac, chain.head_seq, chain.head_mac)


def _resign(key: bytes, chain: AuditChain, intact: bool) -> None:
    """Sign the moved ends; ends found forged are never signed again."""
    chain.signature = _sign(key, chain) if intact else "broken"


def _intact(key: bytes, chain: AuditChain) -> bool:
    return hmac.compare_digest(chain.signature, _sign(key, chain))


async def _postgres(db: AsyncSession, statement: str, **values: Any) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        await db.execute(text(statement), values)


async def lock(db: AsyncSession) -> None:
    """One replica at a time works on the chain, until the transaction ends."""
    await _postgres(db, "SELECT pg_advisory_xact_lock(:key)", key=_LOCK_KEY)


async def _open_guard(db: AsyncSession) -> None:
    """Let this transaction past the trigger that refuses changes to sealed events."""
    await _postgres(db, "SELECT set_config('kchat.audit_purge', 'on', true)")


async def seal_new(
    db: AsyncSession, seen: Callable[[list[AuditEvent]], Any] | None = None
) -> tuple[int, bool]:
    """Seal what is not sealed yet: (events sealed, whether an existing trail started a new chain).

    `seen` gets each batch. Needs `lock`; the caller commits."""
    key = _key()
    chain = await db.get(AuditChain, 1, populate_existing=True)
    now = utcnow()
    restarted = False
    intact = True
    if chain is not None and chain.key_id == _key_id(key):
        intact = _intact(key, chain)
    else:
        # first run, another key, or somebody removed the chain: the last two must not pass
        # for the first, so any trail with a past counts
        restarted = (await db.exec(select(AuditEvent.id).where(
            col(AuditEvent.at) < now - timedelta(hours=1)).limit(1))).first() is not None
        await _open_guard(db)
        await db.exec(delete(AuditSeal))
        if chain is not None:
            db.expunge(chain)
            await db.exec(delete(AuditChain))
        chain = AuditChain(id=1, key_id=_key_id(key))
    conditions = [
        col(AuditSeal.seq).is_(None),
        or_(col(AuditEvent.at) < now - _OPEN_FOR,
            not_(col(AuditEvent.action).startswith("privacy."))),
    ]
    if chain.swept_at is not None:
        conditions.append(col(AuditEvent.at) >= _utc(chain.swept_at) - _LOOK_BACK)
    sealed = 0
    while True:
        rows = (await db.exec(
            select(AuditEvent)
            .outerjoin(AuditSeal, col(AuditSeal.event_id) == col(AuditEvent.id))
            .where(*conditions)
            .order_by(col(AuditEvent.at), col(AuditEvent.id)).limit(_BATCH)
        )).all()
        for row in rows:
            chain.head_seq += 1
            chain.head_mac = _seal(key, chain.head_mac, chain.head_seq, row)
            db.add(AuditSeal(seq=chain.head_seq, event_id=row.id, mac=chain.head_mac))
        await db.flush()
        sealed += len(rows)
        if rows and seen is not None:
            await seen(list(rows))
        if len(rows) < _BATCH:
            break
        await asyncio.sleep(0)
    chain.swept_at = now
    _resign(key, chain, intact)
    db.add(chain)
    await db.flush()
    if sealed:
        # the log copy of the head: what a rolled-back database is compared with
        log.info("audit chain sealed to %d %s", chain.head_seq, chain.head_mac)
    return sealed, restarted


async def purge(db: AsyncSession, cutoff: datetime) -> int:
    """Delete the chain's oldest events up to the first one not past `cutoff`; returns count."""
    await lock(db)
    await seal_new(db)
    chain = await db.get(AuditChain, 1)
    kept = (await db.exec(
        select(func.min(AuditSeal.seq))
        .join(AuditEvent, col(AuditEvent.id) == col(AuditSeal.event_id))
        .where(col(AuditEvent.at) >= cutoff)
    )).one()
    last = (await db.exec(
        select(AuditSeal)
        .where(col(AuditSeal.seq) < kept if kept is not None else col(AuditSeal.seq) > 0)
        .order_by(col(AuditSeal.seq).desc()).limit(1)
    )).first()
    if chain is None or last is None:
        return 0
    await _open_guard(db)
    upto, mac = last.seq, last.mac
    intact = _intact(_key(), chain)
    gone = (await db.exec(delete(AuditEvent).where(col(AuditEvent.id).in_(
        select(AuditSeal.event_id).where(col(AuditSeal.seq) <= upto))))).rowcount
    await db.exec(delete(AuditSeal).where(col(AuditSeal.seq) <= upto))
    chain.start_seq, chain.start_mac = upto, mac
    _resign(_key(), chain, intact)
    db.add(chain)
    await db.flush()
    return gone


async def verify(db: AsyncSession) -> dict[str, Any]:
    """Check every seal against its event and store the outcome. Needs `lock`.

    `changed`/`missing`: events altered or gone; `unsealed`: put in behind the chain's back;
    `ends`: the chain itself cut or edited."""
    key = _key()
    chain = await db.get(AuditChain, 1, populate_existing=True)
    changed: list[str] = []
    missing: list[str] = []
    checked = 0
    if chain is None:
        return {"ok": True, "checked": 0, "changed": 0, "missing": 0, "unsealed": 0, "ends": True,
                "ids": []}
    seq, before = chain.start_seq, chain.start_mac
    gaps = 0
    while True:
        rows = (await db.exec(
            select(AuditSeal, AuditEvent)
            .outerjoin(AuditEvent, col(AuditEvent.id) == col(AuditSeal.event_id))
            .where(col(AuditSeal.seq) > seq)
            .order_by(col(AuditSeal.seq)).limit(_BATCH)
            .execution_options(populate_existing=True)
        )).all()
        for seal, row in rows:
            gaps += seal.seq - seq - 1
            if row is None:
                missing.append(seal.event_id)
            elif not hmac.compare_digest(_seal(key, before, seal.seq, row), seal.mac):
                changed.append(seal.event_id)
            seq, before = seal.seq, seal.mac
            checked += 1
        db.expunge_all()
        if len(rows) < _BATCH:
            break
        await asyncio.sleep(0)
    unsealed = (await db.exec(
        select(func.count()).select_from(AuditEvent)
        .outerjoin(AuditSeal, col(AuditSeal.event_id) == col(AuditEvent.id))
        .where(and_(col(AuditSeal.seq).is_(None), col(AuditEvent.at) < utcnow() - _LOOK_BACK))
    )).one()
    ends = (_intact(key, chain)
            and (seq, before) == (chain.head_seq, chain.head_mac))
    result = {
        "ok": not changed and not missing and not unsealed and not gaps and ends,
        "checked": checked, "changed": len(changed), "missing": len(missing) + gaps,
        "unsealed": int(unsealed), "ends": ends, "ids": (changed + missing)[:_LISTED],
    }
    # `expunge_all` let go of the row
    chain = await db.get(AuditChain, 1)
    if chain is not None:
        chain.checked_at, chain.result = utcnow(), result
        db.add(chain)
        await db.flush()
    return result


__all__ = ["lock", "purge", "seal_new", "verify"]
