"""Pictures and audio made inside a chat: feature switch, boundary, later context."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from patching import patch_package

from app.models.chat import ChatSession, Message, Role, SessionKind
from app.models.governance import Governance
from app.routers import sessions
from app.services import chat as chat_service

STRICT_CHAT = {
    "id": "local/qwen", "kinds": ["chat"], "dataBoundary": "self_hosted", "strictLocal": True,
}


def _chat(**over) -> ChatSession:
    return ChatSession(**{"id": "s1", "user_id": "u1", "kind": SessionKind.chat,
                          "model": STRICT_CHAT["id"], **over})


@pytest.fixture
def history(monkeypatch):
    rows: list[Message] = []

    async def policy():
        return Governance(internal_data_strict_local=False, pii_masking=True)

    async def read(db, session_id):
        return rows

    async def no_files(db, session):
        return []

    patch_package(monkeypatch, sessions, "_require_egress_policy", policy)
    patch_package(monkeypatch, sessions, "_history", read)
    patch_package(monkeypatch, sessions, "_opened_files", no_files)
    return rows


async def _boundary(session: ChatSession, text: str = "여우 그림", *, prompt_only: bool = True):
    return await sessions.media._media_boundary(
        None, session, [STRICT_CHAT], text, prompt_only=prompt_only)


@pytest.mark.asyncio
async def test_a_prompt_may_go_to_the_picked_outside_model_from_a_strict_local_chat(history):
    history.append(Message(session_id="s1", role=Role.user, content="앞선 질문"))
    assert not (await _boundary(_chat())).strict
    # Personal data in the prompt is still masked on the way out.
    masked = await _boundary(_chat(), "010-1234-5678 명함")
    assert masked.reason == "mask_external" and "010-1234-5678" not in masked.text


@pytest.mark.asyncio
async def test_internal_material_or_a_local_only_chat_stays_inside(history):
    assert (await _boundary(_chat(local_only=True))).strict
    assert (await _boundary(_chat(project_id="p1"))).strict
    assert (await _boundary(_chat(internal_data=True))).strict
    # A document surface, or a call that carries more than the typed prompt.
    assert (await _boundary(_chat(kind=SessionKind.report))).strict
    assert (await _boundary(_chat(), prompt_only=False)).strict
    history.append(Message(session_id="s1", role=Role.user, content="요약",
                           attachments=[{"id": "f"}]))
    assert (await _boundary(_chat())).strict


@pytest.mark.asyncio
async def test_a_chat_refuses_what_the_admin_turned_off(monkeypatch):
    async def enabled():
        return ["chat", "image"]

    monkeypatch.setattr(sessions.crud.settings_store, "enabled_kinds", enabled)
    await sessions.media._refuse_media_off(_chat(), SessionKind.image)
    with pytest.raises(HTTPException) as refused:
        await sessions.media._refuse_media_off(_chat(), SessionKind.av)
    assert refused.value.status_code == 403


def test_the_model_reads_that_a_picture_was_shown():
    picture = chat_service.media_answer("s1", ["a1"], media="image_edit")
    assert "image" in chat_service.media_note(picture)
    assert "audio" in chat_service.media_note(chat_service.media_answer("s1", ["a1"], media="av"))
    said = Message(session_id="s1", role=Role.assistant, content="답")
    assert chat_service.media_note(said) == ""
