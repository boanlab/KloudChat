"""What a turn, a charge or an outside server leaves behind when it fails part way."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.chat import ChatSession, SessionKind
from app.pipeline.bundle import Bundle, Part, Request
from app.routers import sessions, user_pipelines, workspace
from app.services import credits, files, governance, mcp, sandbox
from app.services.tools import registry


async def test_a_turn_that_raises_does_not_keep_the_conversation_busy() -> None:
    async def turn():
        sessions._watch_stop("s-broken", asyncio.Event())
        yield "data: {}\n\n"
        raise RuntimeError("late failure")

    assert [c async for c in sessions._detached(turn())] == ["data: {}\n\n"]
    assert not sessions.turn_running_here("s-broken")


async def test_an_older_turn_leaves_the_newer_ones_claim() -> None:
    newer, older = asyncio.Event(), asyncio.Event()
    sessions._watch_stop("s", newer)
    sessions._watch_stop("s", older)
    sessions._unwatch_stop("s", older)
    assert sessions.turn_running_here("s")
    sessions._unwatch_stop("s", newer)
    assert not sessions.turn_running_here("s")


def test_printed_nuls_never_reach_a_row() -> None:
    result = sandbox.interpret({"stdout": "a\x00b", "stderr": ""})
    assert "\x00" not in repr(result) and "\\x00" not in repr(result)
    assert files.storable_tree([{"code": "x\x00", "n": 1}]) == [{"code": "x", "n": 1}]


def test_a_rolled_back_charge_is_not_applied_later() -> None:
    db = Session(create_engine("sqlite://"))
    db.info[credits._DELTAS] = [("u", 7)]
    db.begin()
    db.rollback()
    assert credits._DELTAS not in db.info


def test_internal_material_is_remembered_after_the_project_is_left() -> None:
    session = ChatSession(user_id="u", kind=SessionKind.chat, internal_data=True)
    assert session.project_id is None
    assert sessions._internal_data_present(session, None, None, [])
    session.internal_data = False
    assert not sessions._internal_data_present(session, None, None, [])


def test_an_edit_saved_during_a_fact_check_is_kept() -> None:
    read = {"id": "a", "content": "처음"}
    artifact = SimpleNamespace(data={"sections": [{"id": "a", "content": "고친 글"}]})
    assert workspace._with_note(artifact, "sections", "a", read, {"claims": []}) is False
    assert artifact.data == {"sections": [{"id": "a", "content": "고친 글"}]}
    artifact.data = {"sections": [dict(read), {"id": "b", "content": "다른 절 수정"}]}
    assert workspace._with_note(artifact, "sections", "a", read, {"claims": []}) is True
    assert artifact.data["sections"][0]["factCheck"] == {"claims": []}
    assert artifact.data["sections"][1]["content"] == "다른 절 수정"


def test_a_resumed_run_is_masked_before_it_leaves() -> None:
    work = Bundle(request=Request(text="", model="m", api_key=""))
    work.answers = {"q": "010-1234-5678"}
    work.request.untrusted = ["연락처 010-1234-5678"]
    work.material.parts = [Part("담당 010-1234-5678", "answer")]
    user_pipelines._mask_work(work, governance.mask)
    assert "1234" not in repr((work.answers, work.request.untrusted, work.material.parts))


def test_a_connectors_tool_names_fit_every_provider() -> None:
    assert registry.qualified("jira", "search") == "mcp__jira__search"
    names = {registry.qualified(slug, tool) for slug in ("사내-위키", "사내-문서", "a" * 60)
             for tool in ("search", "검색", "t" * 70)}
    assert len(names) == 9
    assert all(n.isascii() and len(n) <= 64 for n in names)


_SERVER = """
import json, sys
sys.stderr.write("log line\\n" * 40000); sys.stderr.flush()
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    text = "x" * 200000 if m["method"] == "tools/call" else ""
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"],
                      "result": {"content": [{"type": "text", "text": text}]}}), flush=True)
"""


async def test_a_talkative_server_with_a_long_answer_is_read(monkeypatch) -> None:
    monkeypatch.setattr(mcp, "command_argv", lambda *_a: [sys.executable, "-c", _SERVER])
    said = await asyncio.wait_for(mcp.call_tool("stdio", "x", "t", {}), timeout=20)
    assert len(said) == 200000


async def test_a_server_that_never_answers_is_not_left_running(monkeypatch) -> None:
    made: list[asyncio.subprocess.Process] = []
    real = asyncio.create_subprocess_exec

    async def spawn(*argv, **kwargs):
        made.append(await real(*argv, **kwargs))
        return made[-1]

    monkeypatch.setattr(mcp.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(mcp, "command_argv",
                        lambda *_a: [sys.executable, "-c", "import time; time.sleep(60)"])
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(1):
            await mcp.list_tools("stdio", "x")
    await asyncio.wait_for(made[0].wait(), timeout=10)

