"""Pictures attached to a turn: which rasters travel, seen only by vision models that run inside."""

from __future__ import annotations

import pytest

from app.services import files as file_service
from app.services import pictures
from app.services.context import with_pictures
from app.services.pictures import MAX_PICTURE_BYTES, can_be_seen
from app.services.workspace_context import ContextFile, _file_report, reads_pictures

# ── what may travel ────────────────────────────────────────────────────


@pytest.mark.parametrize("mime", pictures.EMBEDDABLE)
def test_every_raster_a_document_may_carry_may_also_be_looked_at(mime):
    """`can_be_seen` accepts exactly the rasters in `pictures.EMBEDDABLE`."""
    assert can_be_seen(mime, 1_000)


def test_svg_is_a_document_and_does_not_travel_as_a_picture():
    assert not can_be_seen("image/svg+xml", 1_000)


@pytest.mark.parametrize("mime", ["application/pdf", "text/plain", "audio/mpeg", ""])
def test_anything_that_is_not_a_raster_is_not_a_picture(mime):
    assert not can_be_seen(mime, 1_000)


def test_a_picture_too_large_to_send_is_not_sent():
    """Pictures over `MAX_PICTURE_BYTES` are not sent."""
    assert can_be_seen("image/png", MAX_PICTURE_BYTES)
    assert not can_be_seen("image/png", MAX_PICTURE_BYTES + 1)


def test_an_empty_file_is_not_a_picture():
    assert not can_be_seen("image/png", 0)


# ── which turns may look ───────────────────────────────────────────────


def test_only_a_model_that_says_so_and_runs_inside_reads_pictures():
    strict = {"supportsVision": True, "strictLocal": True}
    assert reads_pictures(strict)

    # External models never see pictures; a model must declare vision, not be tried.
    assert not reads_pictures({"supportsVision": True, "strictLocal": False})
    # a `local/` model that may hand over reads them; its picture turn stays off the twin
    assert reads_pictures({"id": "local/qwen", "supportsVision": True, "strictLocal": False,
                           "dataBoundary": "hybrid"})
    assert not reads_pictures({"id": "qwen/qwen", "supportsVision": True, "strictLocal": False,
                               "dataBoundary": "hybrid"})
    assert not reads_pictures({"id": "local/qwen", "supportsVision": False,
                               "dataBoundary": "hybrid"})
    assert not reads_pictures({"supportsVision": False, "strictLocal": True})
    assert not reads_pictures({"strictLocal": True})
    assert not reads_pictures({})
    assert not reads_pictures(None)


# ── what the model is told ─────────────────────────────────────────────


def test_a_picture_that_was_looked_at_is_reported_as_one():
    report = _file_report((ContextFile("shot.png", "picture", 0, 0),), ())
    assert "shot.png" in report
    assert "그림" in report
    assert "꺼내지 못함" not in report


def test_a_picture_this_model_cannot_see_says_which_it_is():
    """An unseen picture is reported as unseen, not as a failed file."""
    report = _file_report((ContextFile("shot.png", "picture_unseen", 0, 0),), ())
    assert "shot.png" in report
    assert "지어내지" in report or "지어내" in report


# ── the upload, and the wire ───────────────────────────────────────────


def test_a_picture_is_not_a_document_that_failed_to_parse():
    """A raster extracts to empty text without error; SVG and audio still raise."""
    assert file_service.extract_text("shot.png", "image/png", b"x" * 1_000) == ""
    with pytest.raises(RuntimeError, match="PNG"):
        file_service.extract_text("d.svg", "image/svg+xml", b"<svg/>")
    with pytest.raises(RuntimeError):
        file_service.extract_text("clip.mp3", "audio/mpeg", b"x" * 10)


URI = "data:image/png;base64,AAAA"


def test_the_picture_rides_on_the_last_thing_the_person_said():
    messages = [
        {"role": "system", "content": "규칙"},
        {"role": "user", "content": "앞선 질문"},
        {"role": "assistant", "content": "앞선 답"},
        {"role": "user", "content": "이 그림 읽어줘"},
    ]
    out = with_pictures(messages, [URI])
    assert [m["role"] for m in out] == [m["role"] for m in messages]
    assert out[1]["content"] == "앞선 질문"
    assert out[3]["content"] == [
        {"type": "text", "text": "이 그림 읽어줘"},
        {"type": "image_url", "image_url": {"url": URI}},
    ]


def test_no_picture_leaves_the_transcript_exactly_as_it_was():
    """With no pictures the same list object is returned."""
    messages = [{"role": "user", "content": "질문"}]
    assert with_pictures(messages, []) is messages


def test_a_transcript_with_nobody_to_attach_to_is_left_alone():
    messages = [{"role": "system", "content": "규칙"}]
    assert with_pictures(messages, [URI]) == messages


# ── a turn that carries them ───────────────────────────────────────────


@pytest.mark.parametrize("attached", [True, False], ids=["picture", "no-picture"])
@pytest.mark.asyncio
async def test_a_hybrid_local_model_reads_the_picture_and_the_turn_stays_off_its_twin(
        monkeypatch, attached):
    import test_privacy
    import test_strict_local_reads_the_persons_words_unmasked as chat_turn

    from app.models.chat import ChatSession
    from app.models.governance import Governance
    from app.routers import sessions as sessions_router
    from app.services import models as model_service
    from app.services.workspace_context import TurnPicture, WorkspaceContext

    hybrid = {**test_privacy._external_model("local/qwen"), "dataBoundary": "hybrid",
              "strictLocal": False, "openrouterTwin": "qwen/qwen", "supportsVision": True}
    twin = {**test_privacy._external_model("qwen/qwen"), "dataBoundary": "external"}
    picture = TurnPicture("shot.png", "image/png", "data:image/png;base64,AAAA")

    async def context(*_args, **kwargs):
        shown = (picture,) if attached and kwargs.get("vision") else ()
        return WorkspaceContext((), (), pictures=shown)

    async def patched(mp, **kwargs):
        await test_privacy._patch_guard_dependencies(mp, **kwargs)
        mp.setattr(sessions_router.send, "assemble", context)

    monkeypatch.setattr(chat_turn, "_patch_guard_dependencies", patched)
    captured, _db = await chat_turn._send(
        monkeypatch, session=ChatSession(user_id="u-pic", model="local/qwen"),
        models=[hybrid, twin], policy=Governance(external_data_guard=True),
        content="이 사진에 뭐가 보여?")
    if attached:
        assert "data:image/png;base64,AAAA" in str(captured["messages"])
        assert captured["twin_writer"] is None
        assert model_service.TURN_MAY_LEAVE.get() is False
    else:
        assert captured["twin_writer"]["id"] == "qwen/qwen"
        assert model_service.TURN_MAY_LEAVE.get() is True
