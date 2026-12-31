"""The event stream of a turn: heartbeat, stop, disconnect."""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import AsyncIterator
from contextvars import ContextVar, copy_context
from typing import Any

from fastapi import status
from sqlmodel import col, select

from app.core.db import SessionLocal
from app.core.deps import CurrentUser, DbSession
from app.models.chat import Message, Role
from app.models.user import User
from app.pipeline.runner import records_default as pipeline_records_on
from app.pipeline.stage import StepRecord
from app.routers.sessions.claims import (
    _DETACHED,
    _TURN_CLAIM,
    _TURN_SIGNALS,
    _keep_claim,
    _release_turn,
    _stopped_failure,
    _unwatch_stop,
    _watch_stop,
    fire_stop_locally,
)
from app.routers.sessions.common import _owned, log, router
from app.services import chat as chat_service
from app.services import saturation, stop_signal
from app.services.credits import charge_for_tokens, settle

#: Current turn's `route` record, shown first by `_survive_disconnect` (set by `send_message`).
_ROUTE: ContextVar[StepRecord | None] = ContextVar("turn_route", default=None)


async def _routed(record: StepRecord, events: AsyncIterator[str]) -> AsyncIterator[str]:
    if not pipeline_records_on():
        async for chunk in events:
            yield chunk
        return
    shown = False
    async for chunk in events:
        if not shown and '"privacy_route"' not in chunk[:40]:
            shown = True
            yield chat_service.sse(record.wire())
        yield chunk
    if not shown:
        yield chat_service.sse(record.wire())

#: Key echoed in an upstream error body; reason shown on screen.
_SECRET_IN_REASON = re.compile(r"sk-[A-Za-z0-9_\-]+")


#: Provider wordings for prompt overflow: vLLM, OpenAI, Anthropic, LiteLLM.
_CONTEXT_OVERFLOW = re.compile(
    r"context[ _]length|maximum context|max(?:imum)? (?:input|prompt)? ?tokens?|"
    r"too many tokens|prompt is too long|input is too long|exceeds? the (?:model|context)|"
    r"token limit|context window|input length|ContextWindowExceeded",
    re.I,
)


def _context_overflow(failure: str) -> bool:
    """Whether an upstream 4xx is a context-window overflow."""
    head, _, tail = failure.partition(": ")
    return head.strip() in ("upstream_400", "upstream_413", "upstream_422") and bool(
        _CONTEXT_OVERFLOW.search(tail)
    )


def _error_event(
    message: str, exc: BaseException | None = None, *, code: str | None = None
) -> dict[str, Any]:
    """SSE error with a machine code and bounded, redacted upstream reason."""
    reason = ""
    if isinstance(exc, chat_service.ChatStreamError):
        head, _, tail = str(exc).partition(": ")
        code = code or head.strip() or "upstream_failed"
        reason = _SECRET_IN_REASON.sub("sk-…", tail.strip())[:200]
    code = code or "internal_error"
    event: dict[str, Any] = {"type": "error", "code": code, "message": message}
    if reason:
        event["reason"] = reason
    return event


async def _until_stopped(
    events: AsyncIterator[dict[str, Any]], stopping: asyncio.Event
) -> AsyncIterator[dict[str, Any]]:
    """Races stream delivery against cancellation and closes the upstream generator."""
    iterator = events.__aiter__()
    loop = asyncio.get_running_loop()
    # one context for all steps and the close: a stage's context-variable token must be
    # reset in the context it was set in
    steps = copy_context()
    waiting = asyncio.ensure_future(stopping.wait())
    try:
        while not stopping.is_set():
            nxt = loop.create_task(anext(iterator), context=steps)
            done, _ = await asyncio.wait({nxt, waiting}, return_when=asyncio.FIRST_COMPLETED)
            if nxt not in done:
                # cancel+await pending read before `aclose()`, else it raises on a running generator
                nxt.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await nxt
                return
            try:
                event = nxt.result()
            except StopAsyncIteration:
                return
            yield event
    finally:
        waiting.cancel()
        await loop.create_task(iterator.aclose(), context=steps)


async def _stoppable(session_id: str, stopping: asyncio.Event,
                     events: AsyncIterator[str]) -> AsyncIterator[str]:
    """A report or deck turn the stop button reaches, here or on another replica (`_STOPPING`)."""
    _watch_stop(session_id, stopping)
    try:
        async for chunk in events:
            yield chunk
    finally:
        _unwatch_stop(session_id, stopping)


async def _settle_plan_tokens(session_id: str, user_id: str, model: dict,
                              outline_model: dict | None, usage: dict, *, surface: str) -> None:
    """Charges a planning pass whose outline is written straight away (no card, no message of
    its own); a twin's tokens and the stages' own stay in the turn's
    ledgers for the writing pass to bill."""
    spent = [(model, usage.get("inputTokens", 0), usage.get("outputTokens", 0)),
             (outline_model or model, usage.get("outlineInputTokens", 0),
              usage.get("outlineOutputTokens", 0))]
    try:
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            if user is None:
                return
            for row, tokens_in, tokens_out in spent:
                if tokens_in or tokens_out:
                    settle(db, user, charge_for_tokens(row, tokens_in, tokens_out),
                           reason="document.plan", session_id=session_id, model=row["id"],
                           surface=surface)
            await db.commit()
    except Exception:  # noqa: BLE001 — the document is still written
        log.exception("planning tokens of session %s not settled", session_id)


async def _settle_stopped_document(*, session_id: str, user_id: str, model: dict,
                                   outline_model: dict | None, usage: dict,
                                   reason: str) -> AsyncIterator[str]:
    """A report or deck stopped before storing: no artifact, the question marked stopped, tokens
    so far billed."""
    # each model's tokens at its price; a part that spent nothing costs nothing
    spent = [(model, usage.get("inputTokens", 0), usage.get("outputTokens", 0)),
             (outline_model or model, usage.get("outlineInputTokens", 0),
              usage.get("outlineOutputTokens", 0))]
    credits = sum(charge_for_tokens(row, i, o) for row, i, o in spent if i or o)
    twin_bill = await saturation.charges(usage, charge_for_tokens)
    try:
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            last = (await db.exec(
                select(Message).where(Message.session_id == session_id)
                .order_by(col(Message.created_at).desc()).limit(1)
            )).first()
            if last is not None and last.role is Role.user and last.failure is None:
                last.failure = _stopped_failure()
                db.add(last)
            if user is not None:
                settle(db, user, credits, reason=reason, session_id=session_id,
                       model=model["id"])
                for row, paid in twin_bill:
                    settle(db, user, paid, reason=reason, session_id=session_id,
                           model=row["id"])
            await db.commit()
    except Exception:  # noqa: BLE001 — the stream has already ended for the person
        log.exception("stopped document turn in session %s not settled", session_id)
    credits += sum(paid for _, paid in twin_bill)
    yield chat_service.sse({"type": "usage", **usage, "credits": credits})
    yield chat_service.sse({"type": "done"})

#: Idle gap before an SSE comment; under the 60s proxy idle timeout.
HEARTBEAT_SEC = 15.0


async def _heartbeat(events: AsyncIterator[str]) -> AsyncIterator[str]:
    """Relays a stream with SSE heartbeats; pending read kept (`wait_for` could drop an event)."""
    iterator = events.__aiter__()
    nxt = asyncio.ensure_future(anext(iterator))
    try:
        while True:
            done, _ = await asyncio.wait({nxt}, timeout=HEARTBEAT_SEC)
            if not done:
                yield ": keep-alive\n\n"
                continue
            try:
                event = nxt.result()
            except StopAsyncIteration:
                return
            yield event
            nxt = asyncio.ensure_future(anext(iterator))
    finally:
        if not nxt.done():
            nxt.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await nxt
        await iterator.aclose()


def _survive_disconnect(events: AsyncIterator[str]) -> AsyncIterator[str]:
    """Turn response: survives a departed reader, heartbeats while silent, route record first;
    owns the request's turn claim from here (kept fresh, released at the end)."""
    if (record := _ROUTE.get()) is not None:
        _ROUTE.set(None)
        events = _routed(record, events)
    claim = _TURN_CLAIM.get()
    _TURN_CLAIM.set(None)
    return _heartbeat(_detached(events, claim))


async def _detached(events: AsyncIterator[str],
                    claim: tuple[str, str] | None = None) -> AsyncIterator[str]:
    """Lets a turn finish unread: work in its own task, this relays its queue."""
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def pump() -> None:
        keeper = asyncio.create_task(_keep_claim(*claim)) if claim else None
        signals: list[tuple[str, asyncio.Event]] = []
        _TURN_SIGNALS.set(signals)
        try:
            async for event in events:
                await queue.put(event)
        except Exception:  # noqa: BLE001 — nobody is left to receive a raise
            log.exception("detached turn failed")
        finally:
            # a turn that raised past its own cleanup must not keep the conversation busy
            for signal in signals:
                _unwatch_stop(*signal)
            try:
                if keeper is not None:
                    keeper.cancel()
                if claim is not None:
                    # every way out, read or not: the next send is let through
                    await _release_turn(*claim)
            finally:
                # the reader is never left waiting
                await queue.put(None)

    task = asyncio.create_task(pump())
    _DETACHED.add(task)
    task.add_done_callback(_DETACHED.discard)

    while (event := await queue.get()) is not None:
        yield event


@router.post("/{session_id}/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop_turn(session_id: str, user: CurrentUser, db: DbSession):
    """Asks the turn running on this session to stop. Idempotent."""
    # closed socket = answer still wanted
    await _owned(db, user, session_id)
    # this process first, then other replicas (superseded turn may run there)
    fire_stop_locally(session_id)
    await stop_signal.broadcast(session_id)
    # release the claim so the next message isn't refused
    await _release_turn(session_id, token="")
