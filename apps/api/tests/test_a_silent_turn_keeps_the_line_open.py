"""`_heartbeat` keeps an idle SSE stream alive under proxy idle timeouts."""

from __future__ import annotations

import asyncio
import inspect

import pytest

from app.routers import sessions


async def _silent_then(events: list[str], quiet: float):
    for event in events:
        await asyncio.sleep(quiet)
        yield event


@pytest.mark.asyncio
async def test_silence_is_filled_with_comments_and_the_events_still_arrive(monkeypatch) -> None:
    monkeypatch.setattr(sessions.stream, "HEARTBEAT_SEC", 0.02)
    turn = _silent_then(["data: a\n\n", "data: b\n\n"], 0.07)
    out = [line async for line in sessions.stream._heartbeat(turn)]
    assert [line for line in out if line.startswith("data:")] == ["data: a\n\n", "data: b\n\n"]
    # Heartbeats are SSE comments, never `data:` events.
    beats = [line for line in out if not line.startswith("data:")]
    assert len(beats) >= 2
    assert all(line.startswith(":") and line.endswith("\n\n") for line in beats)
    assert out.index("data: a\n\n") < out.index("data: b\n\n")


@pytest.mark.asyncio
async def test_a_turn_that_keeps_talking_is_not_interrupted(monkeypatch) -> None:
    monkeypatch.setattr(sessions.stream, "HEARTBEAT_SEC", 0.2)
    out = [
        line async for line in sessions.stream._heartbeat(_silent_then(["data: 1\n\n"] * 5, 0.001))
    ]
    assert out == ["data: 1\n\n"] * 5


@pytest.mark.asyncio
async def test_a_reader_leaving_still_closes_the_turn_beneath(monkeypatch) -> None:
    """Closing the relay unwinds the generator under it."""
    monkeypatch.setattr(sessions.stream, "HEARTBEAT_SEC", 0.01)
    closed = asyncio.Event()

    async def turn():
        try:
            yield "data: first\n\n"
            await asyncio.sleep(10)
            yield "data: never\n\n"
        finally:
            closed.set()

    relay = sessions.stream._heartbeat(turn())
    assert await anext(relay) == "data: first\n\n"
    assert (await anext(relay)).startswith(":")
    await relay.aclose()
    assert closed.is_set()


def test_every_streamed_route_beats() -> None:
    """Every streamed route goes through the heartbeat."""
    assert "_heartbeat(" in inspect.getsource(sessions.stream._survive_disconnect)
    # Under the shortest common proxy idle timeout.
    assert sessions.stream.HEARTBEAT_SEC <= 30
