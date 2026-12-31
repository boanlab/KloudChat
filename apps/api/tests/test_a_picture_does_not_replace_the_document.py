"""A picture made outside a picture conversation does not move `session.artifact_id`."""

from __future__ import annotations

import pytest

from app.models.chat import ChatSession, Message, SessionKind
from app.models.workspace import Artifact, ArtifactKind
from app.routers import sessions as router


def _record(kind: SessionKind, media: str = "image") -> tuple[ChatSession, list[Message]]:
    added: list[object] = []
    session = ChatSession(id="s1", user_id="u1", kind=kind, artifact_id="document-1")
    made = Artifact(id="picture-1", user_id="u1", session_id="s1", kind=ArtifactKind.image,
                    title="여우", data={"kind": "image"})
    db = type("Db", (), {"add": lambda self, row: added.append(row)})()
    router.media._record_media(db, session, "여우 그림", [made], media=media)
    return session, [row for row in added if isinstance(row, Message)]


@pytest.mark.parametrize("kind", [SessionKind.report, SessionKind.slides, SessionKind.chat])
def test_a_conversation_keeps_pointing_at_its_document(kind) -> None:
    session, messages = _record(kind)
    assert session.artifact_id == "document-1"
    # The turn is recorded all the same.
    assert len(messages) == 2 and messages[1].artifact_ids == ["picture-1"]


@pytest.mark.parametrize("kind", [SessionKind.image, SessionKind.av])
def test_a_media_conversation_follows_what_was_just_made(kind) -> None:
    assert _record(kind)[0].artifact_id == "picture-1"


def test_both_halves_say_what_was_made() -> None:
    """A retry after a reload makes the same thing again, not a chat answer."""
    _, messages = _record(SessionKind.chat, media="av")
    assert [m.routing for m in messages] == [{"media": "av"}, {"media": "av"}]
