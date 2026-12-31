"""One turn per conversation across replicas: claims, stop signals, drain at shutdown."""

from __future__ import annotations

import asyncio
import os
import socket
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, timedelta

from sqlalchemy import or_
from sqlmodel import col, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import logs
from app.core.config import settings
from app.core.db import SessionLocal
from app.models.chat import ChatSession, Message, Role, TurnFailure
from app.models.user import utcnow
from app.routers.sessions.common import log

#: Claim not renewed for this long (four missed renewals) is a crash leftover; a restarted
#: replica frees its own earlier claims at once (`free_claims_of_earlier_boots`).
_CLAIM_TTL_SEC = 240
#: How often a running turn renews its claim (`_keep_claim`); well inside the TTL.
_CLAIM_REFRESH_SEC = 60.0
#: Claim tokens by session, request → releasing turn.
_CLAIMS: dict[str, str] = {}
#: This request's claim `(session id, token)` until a turn stream takes it over.
_TURN_CLAIM: ContextVar[tuple[str, str] | None] = ContextVar("turn_claim", default=None)
#: Who holds a claim: `<replica>:<boot>:<random>`. The replica name is the container host
#: name (stable across restarts), so a boot can tell its own dead claims; unique per process
#: (`REPLICA_ID`).
_REPLICA = (os.environ.get("REPLICA_ID") or socket.gethostname() or "api").replace(":", "-")[:64]
_BOOT = uuid.uuid4().hex[:12]
#: Set once shutdown starts (`shutdown_started`): a turn stopped from then on was cut by the
#: restart, not its reader, and is stored interrupted.
_SHUTDOWN: dict[str, float | bool] = {"since": 0.0, "stopping": False}


def _claim_token() -> str:
    return f"{_REPLICA}:{_BOOT}:{uuid.uuid4().hex}"


def _stopped_failure() -> TurnFailure:
    """How a turn ended by its stop signal is stored: the reader's stop, or the restart's."""
    return TurnFailure.interrupted if _SHUTDOWN["stopping"] else TurnFailure.stopped


async def _interrupt_turn(session_id: str, token: str) -> bool:
    """Frees `token`'s claim on the session and marks the question it left unanswered as
    interrupted, so the reader is offered a resend instead of a turn that never ends."""
    try:
        async with SessionLocal() as db:
            freed = await db.exec(
                update(ChatSession)
                .where(ChatSession.id == session_id, ChatSession.running_turn == token)
                .values(running_turn=None, running_since=None)
                .execution_options(synchronize_session=False)
            )
            if getattr(freed, "rowcount", 0) != 1:
                return False
            last = (await db.exec(
                select(Message).where(Message.session_id == session_id)
                .order_by(col(Message.created_at).desc()).limit(1)
            )).first()
            if last is not None and last.role is Role.user and last.failure is None:
                last.failure = TurnFailure.interrupted
                db.add(last)
            await db.commit()
    except Exception as exc:  # noqa: BLE001 — the TTL still frees it
        log.warning("turn claim for %s not freed: %s", logs.safe(session_id), logs.safe(exc))
        return False
    if _CLAIMS.get(session_id) == token:
        _CLAIMS.pop(session_id, None)
    return True


async def free_claims_of_earlier_boots() -> int:
    """At startup: frees the claims an earlier boot of this replica held (a crash or a kill
    left them), marking their questions interrupted. Other replicas' claims are untouched."""
    mine = f"{_REPLICA}:"
    now = f"{_REPLICA}:{_BOOT}:"
    try:
        async with SessionLocal() as db:
            held = (await db.exec(
                select(ChatSession.id, ChatSession.running_turn)
                .where(col(ChatSession.running_turn).is_not(None))
            )).all()
    except Exception as exc:  # noqa: BLE001 — the TTL still frees them
        log.warning("earlier turn claims not read: %s", logs.safe(exc))
        return 0
    freed = 0
    for session_id, token in held:
        if token and token.startswith(mine) and not token.startswith(now):
            freed += await _interrupt_turn(session_id, token)
    if freed:
        log.info("freed %d turn claim(s) left by an earlier boot of %s", freed, _REPLICA)
    return freed


def shutdown_started() -> None:
    """Notes when the stop signal arrived; `drain_turns` counts its wait from here."""
    if not _SHUTDOWN["since"]:
        _SHUTDOWN["since"] = time.monotonic()


async def drain_turns(wait_sec: float, *, settle_sec: float = 10.0) -> None:
    """At shutdown: lets this process's turns run until `wait_sec` after the stop signal,
    stops the rest (partial answers kept, stored as interrupted), then frees every claim it
    still holds with its question marked interrupted. Nothing is left locked for the TTL."""
    since = float(_SHUTDOWN["since"]) or time.monotonic()
    running = {task for task in _DETACHED if not task.done()}
    left = max(0.0, wait_sec - (time.monotonic() - since))
    if running and left:
        log.info("shutdown: waiting up to %.0fs for %d turn(s)", left, len(running))
        _, running = await asyncio.wait(running, timeout=left)
    _SHUTDOWN["stopping"] = True
    if running:
        log.warning("shutdown: stopping %d turn(s) still running", len(running))
        for session_id in list(_STOPPING):
            fire_stop_locally(session_id)
        _, running = await asyncio.wait(running, timeout=settle_sec)
    for task in running:
        task.cancel()
    if running:
        await asyncio.wait(running, timeout=5.0)
    for session_id, token in list(_CLAIMS.items()):
        await _interrupt_turn(session_id, token)


async def _claim_turn(db: AsyncSession, session: ChatSession) -> bool:
    """Claims this session's turn across replicas via one conditional update; caller commits."""
    token = _claim_token()
    stale = utcnow() - timedelta(seconds=_CLAIM_TTL_SEC)
    try:
        result = await db.exec(
            update(ChatSession)
            .where(
                ChatSession.id == session.id,
                or_(
                    col(ChatSession.running_turn).is_(None),
                    col(ChatSession.running_since).is_(None),
                    col(ChatSession.running_since) < stale,
                ),
            )
            .values(running_turn=token, running_since=utcnow())
            # decided by the database alone; loaded rows are not compared in Python
            .execution_options(synchronize_session=False)
        )
    except Exception as exc:  # noqa: BLE001 — refused as busy: an unchecked turn may run twice
        log.warning("turn claim for %s failed: %s", logs.safe(session.id), logs.safe(exc))
        return False
    rowcount = getattr(result, "rowcount", None)
    if isinstance(rowcount, int) and rowcount >= 0 and rowcount != 1:
        return False
    _CLAIMS[session.id] = token
    _TURN_CLAIM.set((session.id, token))
    return True


async def _keep_claim(session_id: str, token: str) -> None:
    """Renews `running_since` while this turn still owns the claim; a dead replica stops."""
    while True:
        await asyncio.sleep(_CLAIM_REFRESH_SEC)
        try:
            async with SessionLocal() as db:
                result = await db.exec(
                    update(ChatSession)
                    .where(ChatSession.id == session_id, ChatSession.running_turn == token)
                    .values(running_since=utcnow())
                )
                await db.commit()
        except Exception as exc:  # noqa: BLE001 — tried again next round; the TTL still bounds
            log.warning("turn claim for %s not renewed: %s", logs.safe(session_id),
                        logs.safe(exc))
            continue
        if getattr(result, "rowcount", None) == 0:
            # stopped or released
            return


async def _release_turn(session_id: str, token: str | None = None) -> None:
    """Releases the session's turn: `token`'s claim, this process's (None), or any ("": stop)."""
    if token and _SHUTDOWN["stopping"]:
        # a turn the restart ended: its unanswered question is marked for a resend
        await _interrupt_turn(session_id, token)
        return
    if token is None:
        token = _CLAIMS.pop(session_id, None)
        if token is None:
            # unclaimed turn (retry harness, rerun)
            return
    elif not token or _CLAIMS.get(session_id) == token:
        # a newer turn's token stays
        _CLAIMS.pop(session_id, None)
    try:
        async with SessionLocal() as db:
            query = update(ChatSession).where(ChatSession.id == session_id)
            if token:
                query = query.where(ChatSession.running_turn == token)
            await db.exec(query.values(running_turn=None, running_since=None))
            await db.commit()
    except Exception as exc:  # noqa: BLE001 — a stuck claim expires; the answer must not fail
        log.warning("turn claim for %s not released: %s", logs.safe(session_id), logs.safe(exc))


def _answer_in_flight(last: Message) -> bool:
    """Whether another replica is likely still writing this answer (stall window)."""
    if last.role is not Role.user or last.failure is not None or last.created_at is None:
        return False
    asked = last.created_at
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo=UTC)
    return (utcnow() - asked).total_seconds() < settings.chat_stall_sec


#: Per-process stop signals; `stop_turn` also broadcasts (`services.stop_signal`).
_STOPPING: dict[str, set[asyncio.Event]] = {}


#: signals registered by the turn a pump runs (`_detached`), dropped however it ends
_TURN_SIGNALS: ContextVar[list[tuple[str, asyncio.Event]] | None] = ContextVar(
    "turn_signals", default=None)


def _watch_stop(session_id: str, stopping: asyncio.Event) -> None:
    """Registers a turn's stop signal."""
    _STOPPING.setdefault(session_id, set()).add(stopping)
    if (mine := _TURN_SIGNALS.get()) is not None:
        mine.append((session_id, stopping))


def _unwatch_stop(session_id: str, stopping: asyncio.Event) -> None:
    """Drops only this turn's signal; a newer turn may own the set."""
    live = _STOPPING.get(session_id)
    if live is not None:
        live.discard(stopping)
        if not live:
            del _STOPPING[session_id]


def turn_running_here(session_id: str) -> bool:
    """Whether this process is still writing an unstopped answer here (→ `session_busy`)."""
    return any(not signal.is_set() for signal in _STOPPING.get(session_id, set()))


def fire_stop_locally(session_id: str) -> None:
    """Sets this process's stop signals for `session_id`."""
    for signal in _STOPPING.get(session_id, set()):
        signal.set()


#: Strong refs; reader-less tasks are otherwise collectible mid-turn.
_DETACHED: set[asyncio.Task] = set()
