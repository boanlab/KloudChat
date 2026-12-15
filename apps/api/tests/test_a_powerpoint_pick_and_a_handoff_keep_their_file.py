"""The file picked on the screen holds on the server: a slides conversation asked for a
PowerPoint file is written by the deck pipeline and stored as that file, a hand-off carries
the pick, and a retry after a reload makes the same file."""

from __future__ import annotations

import inspect

import pytest
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.models.chat import ChatSession, SessionKind
from app.models.workspace import Artifact, ArtifactKind, ArtifactVersion
from app.routers import sessions, user_pipelines
from app.schemas.chat import HandoffIn, SendMessage


@compiles(JSONB, "sqlite")
def _jsonb_on_sqlite(type_, compiler, **kw) -> str:
    return "JSON"


class _User:
    id = "u1"


@pytest.fixture
async def maker(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "file_storage_dir", str(tmp_path))
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: SQLModel.metadata.create_all(
            c, tables=[ChatSession.__table__, Artifact.__table__,
                       ArtifactVersion.__table__]))
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def test_a_deck_is_a_powerpoint_file_unless_the_web_deck_is_named(maker):
    assert sessions._deck_output("") == "pptx"
    assert sessions._deck_output("pptx") == "pptx"
    assert sessions._deck_output("web") == ""
    async with maker() as db:
        session = ChatSession(user_id="u1", kind=SessionKind.slides)
        db.add(session)
        await db.commit()
        # a new conversation: the turn's pick
        assert await sessions._deck_office_target(db, session, {"office": "pptx"})
        assert not await sessions._deck_office_target(db, session, {})
        # an existing document keeps its kind, whatever the turn says
        web = Artifact(user_id="u1", session_id=session.id, kind=ArtifactKind.deck,
                       title="d", data={"slides": []})
        db.add(web)
        await db.commit()
        session.artifact_id = web.id
        assert not await sessions._deck_office_target(db, session, {"office": "pptx"})


async def test_the_written_deck_is_stored_as_a_powerpoint_file_and_versioned(maker):
    slides = [{"layout": "title", "title": "발표", "body": "부제"},
              {"layout": "bullets", "title": "요점", "bullets": ["하나", "둘"]}]
    async with maker() as db:
        session = ChatSession(user_id="u1", kind=SessionKind.slides)
        db.add(session)
        await db.commit()
        first = await sessions._store_office_deck(
            db, session, user_id="u1", project_id=None, title="발표", summary="처음",
            slides=slides, tokens=None, template=None)
        await db.commit()
        made = await db.get(Artifact, first)
        assert made.kind is ArtifactKind.pptx and made.version == 1
        session.artifact_id = first
        again = await sessions._store_office_deck(
            db, session, user_id="u1", project_id=None, title="발표", summary="다시",
            slides=slides, tokens=None, template=None,
            base={"artifactId": first, "version": 1})
        await db.commit()
        assert again == first
        await db.refresh(made)
        assert made.version == 2


def test_the_pick_is_part_of_the_contract_and_kept_for_a_retry():
    assert SendMessage(content="x", outputFormat="pptx").output_format == "pptx"
    assert HandoffIn(kind="slides", outputFormat="pptx").output_format == "pptx"
    source = inspect.getsource(sessions._send_message)
    assert '"outputFormat": payload.output_format' in source
    assert 'turn_options.get("outputFormat")' in source
    # a report made by the person's own pipeline is made as the file picked too
    assert "office: str" in inspect.getsource(user_pipelines.turn_response)
    assert "office=(" in source
