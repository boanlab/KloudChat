"""An agent shared with its files answers others from them; the files stay the owner's."""

from __future__ import annotations

import chat_world
import pytest
from chat_world import ask
from sqlmodel import delete, select

from app.core.deps import current_viewer
from app.models.chat import ChatSession
from app.models.workspace import Agent, Memory, Visibility

world = chat_world.world
QUESTION = "휴학은 언제까지 신청해요?"


async def _share(w, **fields):
    async with w.local() as db:
        agent = await db.get(Agent, "agent-1")
        for name, value in {"visibility": Visibility.org, **fields}.items():
            setattr(agent, name, value)
        db.add(agent)
        await db.commit()


def _tools(w) -> list[str]:
    return w.calls[-1]["tools"]


async def test_the_files_are_searched_for_a_member_only_when_the_owner_lends_them(world):
    await _share(world)
    await ask(world, QUESTION, "member")
    assert "search_knowledge" not in _tools(world)
    listed = {a["id"]: a for a in (await world.client.get("/agents")).json()}["agent-1"]
    assert listed["withheldKnowledge"] and not listed["lentKnowledge"]

    await _share(world, share_knowledge=True)
    sid, _ = await ask(world, QUESTION, "member")
    assert "search_knowledge" in _tools(world)
    assert _preset(world) == "search_knowledge"
    assert any("휴학은 학기 개시일 전까지" in out for out in world.calls[-1]["ctx"].outputs)
    # the conversation is internal from here on
    async with world.local() as db:
        assert (await db.get(ChatSession, sid)).internal_data
    listed = {a["id"]: a for a in (await world.client.get("/agents")).json()}["agent-1"]
    assert listed["lentKnowledge"] and not listed["withheldKnowledge"]


def _preset(w) -> str:
    return (w.calls[-1]["preset"] or ("",))[0]


async def test_the_files_themselves_never_open_for_the_member(world):
    await _share(world, share_knowledge=True)
    world.as_("member")
    assert (await world.client.get("/agents/agent-1/knowledge")).status_code == 404
    world.app.dependency_overrides[current_viewer] = lambda: world.user
    assert (await world.client.get("/files/rules")).status_code == 404
    assert (await world.client.get("/files/rules/content")).status_code == 404
    assert (await world.client.get("/files/rules/text")).status_code == 404
    listed = (await world.client.get("/files")).json()
    assert "rules" not in {f["id"] for f in listed}


@pytest.mark.parametrize("mode", ["open", "sealed"])
async def test_a_copy_answers_from_them_until_the_sharing_ends(world, mode):
    await _share(world, share_knowledge=True, share_mode=mode)
    world.as_("member")
    copy = (await world.client.post("/agents/agent-1/install")).json()
    # nothing is missing, so the copy says nothing of it
    assert "복사되지 않습니다" not in copy["description"]
    sid, _ = await _ask_copy(world, copy["id"])
    assert "search_knowledge" in _tools(world)
    row = {a["id"]: a for a in (await world.client.get("/agents")).json()}[copy["id"]]
    assert row["lentKnowledge"] and not row["hasKnowledge"]

    await _share(world, share_knowledge=False)
    await _ask_copy(world, copy["id"])
    assert "search_knowledge" not in _tools(world)


async def _ask_copy(w, agent_id: str):
    w.as_("member")
    made = await w.client.post("/sessions", json={"kind": "chat", "agentId": agent_id})
    sid = made.json()["id"]
    reply = await w.client.post(f"/sessions/{sid}/messages", json={"content": QUESTION})
    assert reply.status_code == 200, reply.text
    return sid, reply.text


async def test_the_owner_answers_from_their_own_as_before(world):
    sid, _ = await ask(world, QUESTION, "owner")
    assert "search_knowledge" in _tools(world)
    async with world.local() as db:
        assert (await db.get(ChatSession, sid)).internal_data
    world.as_("owner")
    saved = await world.client.patch("/agents/agent-1", json={"shareKnowledge": True,
                                                              "name": "학사 안내"})
    assert saved.status_code == 200 and saved.json()["shareKnowledge"] is True
    async with world.local() as db:
        assert (await db.exec(select(Agent.share_knowledge).where(
            Agent.id == "agent-1"))).one() is True


async def test_with_the_policy_on_an_agents_files_never_reach_an_outside_model(world):
    world.policy.internal_data_strict_local = True
    async with world.local() as db:
        await db.exec(delete(Memory))  # internal by itself
        await db.commit()
    world.as_("owner")

    async def turn(**made):
        sid = (await world.client.post("/sessions", json={"kind": "chat", **made})).json()["id"]
        return await world.client.post(
            f"/sessions/{sid}/messages", json={"content": QUESTION, "model": "cloud/big"})

    assert (await turn(agentId="agent-1")).status_code == 409
    assert not world.calls
    # an internal model stands in once the administrator names one
    world.policy.privacy_safe_model_ids = ["local/m"]
    assert (await turn(agentId="agent-1")).status_code == 200
    assert world.calls[-1]["model"] == "local/m" and world.calls[-1]["strict"]
    # a chat without material still goes where it was sent
    assert (await turn()).status_code == 200
    assert world.calls[-1]["model"] == "cloud/big"
